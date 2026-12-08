"""Voz a texto: graba con arecord/parecord y transcribe con faster-whisper (opcional, en CPU)."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from ark_ai import paths
from ark_ai.hostos import IS_WIN

MAX_SECONDS = 120
log = logging.getLogger("ark_ai.stt")


class SttError(Exception):
    pass


def recorder_command(out: Path) -> list[str] | None:
    """Preferir PulseAudio/PipeWire cuando esté disponible; ALSA queda como respaldo.

    En escritorios Ubuntu/Kubuntu el dispositivo ALSA ``default`` puede no estar
    configurado aunque el micrófono funcione mediante PipeWire/PulseAudio.
    """
    if IS_WIN:  # en Windows se graba dentro del programa, con la biblioteca sounddevice
        try:
            import sounddevice  # noqa: F401
        except Exception:  # noqa: BLE001 - falta el paquete o PortAudio no carga
            return None
        return ["<sounddevice>", str(out)]
    if shutil.which("parecord"):
        return [
            "parecord", "--rate=16000", "--channels=1",
            "--format=s16le", "--file-format=wav", str(out),
        ]
    if shutil.which("arecord"):
        return [
            "arecord", "-q", "-D", "default", "-f", "S16_LE",
            "-r", "16000", "-c", "1", "-t", "wav", str(out),
        ]
    return None


class _SoundDeviceRecorder:
    """Graba el micrófono en un WAV de 16 kHz mono. Imita lo mínimo de subprocess.Popen que usa el resto del código."""

    def __init__(self, out: Path) -> None:
        import wave

        import sounddevice as sd

        self.returncode: int | None = None
        self._wf = wave.open(str(out), "wb")
        self._wf.setnchannels(1)
        self._wf.setsampwidth(2)
        self._wf.setframerate(16000)
        try:
            self._stream = sd.InputStream(samplerate=16000, channels=1, dtype="int16", callback=self._on_audio)
            self._stream.start()
        except Exception:
            self._wf.close()
            raise

    def _on_audio(self, indata, frames, time_info, status) -> None:  # noqa: ARG002 - firma de PortAudio
        self._wf.writeframes(indata.tobytes())

    def _finish(self) -> None:
        if self.returncode is not None:
            return
        try:
            self._stream.stop()  # espera a que termine el último bloque antes de cerrar el archivo
            self._stream.close()
        finally:
            self._wf.close()
            self.returncode = 0

    def poll(self) -> int | None:
        return self.returncode

    def send_signal(self, _sig) -> None:
        self._finish()

    terminate = kill = _finish

    def wait(self, timeout: float | None = None) -> int:  # noqa: ARG002
        self._finish()
        return 0


def _spawn_recorder(cmd: list[str], stderr) -> "subprocess.Popen | _SoundDeviceRecorder":
    if cmd[0] == "<sounddevice>":
        return _SoundDeviceRecorder(Path(cmd[1]))
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=stderr, close_fds=True)


def faster_whisper_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        # CTranslate2 también puede fallar al cargar bibliotecas nativas (OSError),
        # no solamente cuando el paquete no está instalado.
        log.exception("No se pudo cargar faster-whisper")
        return False


def _audio_error(detail: str = "") -> str:
    text = detail.casefold()
    if any(word in text for word in ("permission denied", "access denied")):
        return "No hay permiso para acceder al micrófono. Revisa los permisos de audio de tu sesión."
    if any(word in text for word in ("no such file", "cannot find", "no soundcards", "no such device")):
        return "No se encontró un dispositivo de micrófono disponible. Comprueba la conexión y la configuración de audio."
    if any(word in text for word in ("connection refused", "pulseaudio", "pipewire", "connection failure")):
        return "No se pudo conectar al servidor de audio. Comprueba que PulseAudio o PipeWire esté activo."
    return "No se pudo iniciar o mantener la grabación del micrófono." + (f" Detalle: {detail[:300]}" if detail else "")


class Recorder:
    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._file: Path | None = None
        self._stderr = None
        self._started = 0.0
        self._model = None
        self._model_name = ""

    @property
    def recording(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _read_stderr(self) -> str:
        if self._stderr is None:
            return ""
        try:
            self._stderr.flush()
            self._stderr.seek(0)
            return self._stderr.read().decode("utf-8", errors="replace").strip()
        except Exception:
            return ""

    def _close_stderr(self) -> None:
        if self._stderr is not None:
            try:
                self._stderr.close()
            except OSError:
                pass
            self._stderr = None

    def start(self) -> None:
        if self.recording:
            raise SttError("Ya estoy grabando.")
        if not faster_whisper_available():
            raise SttError("Falta faster-whisper. Instálalo con: pip install faster-whisper")
        self.abort()
        try:
            fd, name = tempfile.mkstemp(
                suffix=".wav", dir=paths.ensure_private_dir(paths.runtime_dir())
            )
            os.close(fd)
            self._file = Path(name)
            cmd = recorder_command(self._file)
            if cmd is None:
                raise SttError(
                    "No encuentro cómo grabar el micrófono (falta sounddevice)." if IS_WIN else
                    "No encuentro parecord ni arecord. Instala pulseaudio-utils o alsa-utils."
                )

            # Guardar stderr en un archivo temporal evita que una tubería llena
            # bloquee el proceso de captura mientras el usuario está hablando.
            self._stderr = tempfile.TemporaryFile()
            self._proc = _spawn_recorder(cmd, self._stderr)

            # Dar tiempo a que el servidor de audio valide la fuente y abra el dispositivo.
            time.sleep(0.4)
            if self._proc.poll() is not None:
                self._proc.wait()
                detail = self._read_stderr()
                self._proc = None
                self._close_stderr()
                self._cleanup()
                raise SttError(_audio_error(detail))

            self._started = time.monotonic()
            log.info("Grabación iniciada mediante %s", cmd[0])
        except SttError:
            raise
        except Exception as exc:
            log.exception("No se pudo iniciar la grabación")
            self.abort()
            raise SttError(_audio_error(str(exc))) from exc

    def _cleanup(self) -> None:
        if self._file and self._file.exists():
            try:
                self._file.unlink()
            except OSError:
                log.warning("No se pudo eliminar el audio temporal %s", self._file)
        self._file = None

    def _stop_process(self) -> Path:
        if self._proc is None or self._file is None:
            raise SttError("No estaba grabando.")
        proc = self._proc
        if proc.poll() is None:
            try:
                proc.send_signal(signal.SIGINT)
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)

        return_code = proc.returncode
        detail = self._read_stderr()
        self._proc = None
        self._close_stderr()

        # parecord/arecord suelen finalizar con 0 al cerrar WAV tras SIGINT.
        if return_code not in (0, -signal.SIGINT, 128 + signal.SIGINT):
            self._cleanup()
            raise SttError(_audio_error(detail or f"El grabador terminó con código {return_code}."))

        if not self._file.exists():
            raise SttError("El grabador terminó, pero no generó el archivo de audio.")
        return self._file

    def abort(self) -> None:
        if self._proc is not None:
            proc = self._proc
            if proc.poll() is None:
                try:
                    proc.send_signal(signal.SIGINT)
                    proc.wait(timeout=2)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    try:
                        proc.kill()
                        proc.wait(timeout=2)
                    except (ProcessLookupError, subprocess.TimeoutExpired):
                        pass
            self._proc = None
        self._close_stderr()
        self._cleanup()

    def _transcribe(self, wav: Path, model_name: str, language: str | None) -> str:
        from faster_whisper import WhisperModel

        if self._model is None or self._model_name != model_name:
            # CPU + int8: funciona en cualquier PC y no ocupa VRAM.
            local = paths.data_dir() / "models" / "whisper" / model_name
            source = str(local) if (local / "model.bin").is_file() else model_name  # local = sin internet
            self._model = WhisperModel(source, device="cpu", compute_type="int8")
            self._model_name = model_name
        segments, _ = self._model.transcribe(str(wav), language=language, vad_filter=True)
        return " ".join(s.text.strip() for s in segments).strip()

    async def stop_and_transcribe(self, model_name: str = "base", language: str | None = None) -> str:
        wav = await asyncio.to_thread(self._stop_process)
        try:
            if wav.stat().st_size < 2000:
                return ""
            return await asyncio.to_thread(self._transcribe, wav, model_name, language)
        finally:
            self._cleanup()

