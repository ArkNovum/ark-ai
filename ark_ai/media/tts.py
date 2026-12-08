"""Texto a voz con Piper (opcional). Mientras suena, se calculan niveles de volumen para animar la figura."""
from __future__ import annotations

import asyncio
import array
import importlib.util
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Callable

from ark_ai import paths
from ark_ai.hostos import FROZEN, IS_WIN, hidden_kwargs, self_command


class TtsError(Exception):
    pass


def piper_command() -> list[str] | None:
    """Prefiere Piper del mismo entorno virtual; así funciona desde el lanzador de escritorio."""
    # piper-tts 1.9 renombró el paquete «piper» a «piper_tts» (y dejó «piper» como alias): se prefiere el nombre nuevo.
    for module in ("piper_tts", "piper"):
        if importlib.util.find_spec(module) is not None:
            if FROZEN:  # dentro del .exe no hay «python -m»: el propio programa ejecuta el módulo
                return self_command("_run-module", module)
            return [sys.executable, "-m", module]
    exe = shutil.which("piper")
    return [exe] if exe else None


def player_commands(wav: Path) -> list[list[str]]:
    """Devuelve los reproductores disponibles en orden de preferencia."""
    commands = []
    if IS_WIN:
        return [["<winsound>", str(wav)]]  # reproductor integrado de Windows (solo WAV)
    for exe, args in (("paplay", []), ("pw-play", []), ("aplay", ["-q"])):
        if shutil.which(exe):
            commands.append([exe, *args, str(wav)])
    return commands


class _WinPlayer:
    """Reproduce un WAV con winsound en un hilo. Imita lo mínimo de subprocess.Popen que usa Speaker."""

    def __init__(self, wav: str) -> None:
        self.returncode: int | None = None
        threading.Thread(target=self._run, args=(wav,), daemon=True).start()

    def _run(self, wav: str) -> None:
        import winsound
        try:
            winsound.PlaySound(wav, winsound.SND_FILENAME)
            code = 0
        except Exception:  # noqa: BLE001
            code = 1
        if self.returncode is None:
            self.returncode = code

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        import winsound
        if self.returncode is None:
            self.returncode = -1
        winsound.PlaySound(None, winsound.SND_PURGE)

    kill = terminate


def _spawn_player(command: list[str]):
    if command[0] == "<winsound>":
        return _WinPlayer(command[1])
    return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def player_command(wav: Path) -> list[str] | None:
    commands = player_commands(wav)
    return commands[0] if commands else None


_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]")


def clean_for_speech(text: str, limit: int = 2000) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"<untrusted_content.*?</untrusted_content>", " ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # [texto](enlace) -> texto
    text = re.sub(r"[`*_#>|~]", "", text)
    text = re.sub(r"https?://\S+", "", text)
    text = _EMOJI.sub("", text)
    return re.sub(r"\s+", " ", text).strip()[:limit]


def split_for_speech(text: str, first: int = 140, rest: int = 260) -> list[str]:
    """Parte el texto en frases para empezar a hablar antes: la primera es corta y las demás se
    sintetizan mientras suena la anterior."""
    sentences = [x for x in re.split(r"(?<=[.!?…:;])\s+", text.strip()) if x]
    chunks: list[str] = []
    cur = ""
    for sentence in sentences:
        limit = first if not chunks else rest
        while len(sentence) > rest:  # frase enorme: se corta en una coma o espacio
            cut = max(sentence.rfind(", ", 0, rest), sentence.rfind(" ", 0, rest))
            cut = cut if cut > 40 else rest
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(sentence[:cut + 1].strip())
            sentence = sentence[cut + 1:].strip()
        if cur and len(cur) + 1 + len(sentence) > limit:
            chunks.append(cur)
            cur = sentence
        else:
            cur = f"{cur} {sentence}".strip()
    if cur:
        chunks.append(cur)
    return [c for c in chunks if c.strip()]


def compute_levels(wav_path: Path, fps: int = 30) -> list[float]:
    """Volumen (0..1) por cada fotograma de animación (solo WAV de 16 bits, como el que genera Piper)."""
    with wave.open(str(wav_path), "rb") as w:
        rate, width, channels = w.getframerate(), w.getsampwidth(), w.getnchannels()
        if width != 2:
            raise TtsError("Formato de audio no soportado (se esperaba 16 bits).")
        step = max(1, rate // fps)
        raw: list[float] = []
        while True:
            chunk = w.readframes(step)
            if not chunk:
                break
            samples = array.array("h")
            samples.frombytes(chunk[: len(chunk) - (len(chunk) % 2)])
            if channels > 1:
                samples = array.array("h", samples[::channels])  # basta un canal para medir volumen
            if not samples:
                continue
            raw.append(math.sqrt(sum(x * x for x in samples) / len(samples)))
    if not raw:
        return []
    peak = sorted(raw)[int(len(raw) * 0.95)] or max(raw) or 1.0
    return [min(1.0, v / peak) for v in raw]


def piper_available(model: str) -> tuple[bool, str]:
    if piper_command() is None:
        return False, "No encuentro Piper (instala piper-tts en el entorno de ARK AI)."
    if not model or not Path(model).is_file():
        return False, "No hay un modelo de voz de Piper (.onnx) configurado."
    if player_command(Path("x.wav")) is None:
        return False, "No encuentro un reproductor de audio (paplay, pw-play o aplay)."
    return True, ""


class Speaker:
    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._cancel = False

    def stop(self) -> None:
        self._cancel = True
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()

    @staticmethod
    async def _synth(text: str, model: str, fps: int) -> tuple[Path, list[float]]:
        """Genera el audio de una frase con Piper y calcula su volumen para animar la figura."""
        fd, name = tempfile.mkstemp(suffix=".wav", dir=paths.ensure_private_dir(paths.runtime_dir()))
        os.close(fd)
        wav = Path(name)
        try:
            def run() -> None:
                res = subprocess.run([*piper_command(), "-m", model, "-f", str(wav)],
                                     input=text.encode("utf-8"), capture_output=True, timeout=120,
                                     **hidden_kwargs())
                if res.returncode != 0 or not wav.exists() or wav.stat().st_size < 100:
                    raise TtsError("Piper no pudo generar el audio.")

            await asyncio.to_thread(run)
            return wav, await asyncio.to_thread(compute_levels, wav, fps)
        except BaseException:
            wav.unlink(missing_ok=True)
            raise

    async def speak(self, text: str, model: str, on_level: Callable[[float], None], fps: int = 30) -> None:
        ok, why = piper_available(model)
        if not ok:
            raise TtsError(why)
        chunks = split_for_speech(clean_for_speech(text))
        if not chunks:
            return
        self._cancel = False
        current: asyncio.Task | None = asyncio.ensure_future(self._synth(chunks[0], model, fps))
        pending: asyncio.Task | None = None
        wav: Path | None = None
        try:
            for index in range(len(chunks)):
                wav, levels = await current
                current = None
                if self._cancel:
                    return
                if index + 1 < len(chunks):  # mientras suena esta frase, ya se prepara la siguiente
                    pending = asyncio.ensure_future(self._synth(chunks[index + 1], model, fps))
                await self._play(wav, levels, on_level, fps)
                wav.unlink(missing_ok=True)
                wav = None
                if self._cancel:
                    return
                current, pending = pending, None
        finally:
            on_level(0.0)
            self.stop()
            for task in (current, pending):
                if task is not None:
                    try:
                        done_wav, _ = await task
                        done_wav.unlink(missing_ok=True)
                    except BaseException:  # noqa: BLE001 - limpieza: ya no importa el resultado
                        pass
            if wav is not None:
                wav.unlink(missing_ok=True)

    async def _play(self, wav: Path, levels: list[float], on_level: Callable[[float], None], fps: int) -> None:
        last_error: Exception | None = None
        for command in player_commands(wav):
            if self._cancel:
                return
            try:
                self._proc = _spawn_player(command)
            except OSError as exc:
                last_error = exc
                continue
            started = time.monotonic()
            while self._proc.poll() is None and not self._cancel:
                i = int((time.monotonic() - started) * fps)  # sigue el reloj: no se desfasa del audio
                on_level(levels[min(i, len(levels) - 1)] if levels else 0.5)
                await asyncio.sleep(1 / fps)
            if self._cancel or self._proc.returncode == 0:
                return
            last_error = RuntimeError(f"{command[0]} terminó con código {self._proc.returncode}")
        detail = f" ({last_error})" if last_error else ""
        raise TtsError("No se pudo reproducir la respuesta de voz." + detail)


async def generate_file(text: str, model: str, target: Path) -> None:
    """Genera un WAV con Piper; el destino lo valida previamente la herramienta."""
    command = piper_command()
    if command is None:
        raise TtsError("Falta Piper. Instala piper-tts y configura un modelo .onnx en Ajustes > Multimedia.")
    if not model or not Path(model).is_file():
        raise TtsError("Configura un modelo .onnx de Piper en Ajustes > Multimedia.")
    text = clean_for_speech(text, limit=5000)
    if not text:
        raise TtsError("No hay texto para convertir en audio.")

    def synth() -> None:
        result = subprocess.run([*command, "-m", model, "-f", str(target)],
                                input=text.encode("utf-8"), capture_output=True, timeout=180,
                                **hidden_kwargs())
        if result.returncode != 0:
            raise TtsError("Piper no pudo generar el archivo de audio.")
    await asyncio.to_thread(synth)
