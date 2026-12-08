"""Preparación inicial en Windows (la ejecuta el instalador, y se puede repetir con «ark-ai setup»).

Descarga lo que es demasiado grande para ir dentro del instalador: Ollama, el modelo de IA y el modelo del
micrófono. Copia la voz en español que viene con el programa y deja los ajustes iniciales listos.
Si se corta la conexión, basta volver a ejecutarlo: continúa donde se quedó.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from ark_ai import paths
from ark_ai.hostos import app_dir
from ark_ai.linux import ollama_local

DEFAULT_MODEL = "qwen3.5:4b"
OLLAMA_URL = os.environ.get(
    "ARK_OLLAMA_URL", "https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip")


def say(msg: str) -> None:
    print(f"-> {msg}", flush=True)


def ok(msg: str) -> None:
    print(f"OK {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"! {msg}", file=sys.stderr, flush=True)


def _download(url: str, dest: Path) -> None:
    """Descarga con barra de progreso sencilla (una línea cada 5 %)."""
    req = urllib.request.Request(url, headers={"User-Agent": "ark-ai-setup"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done, last = 0, -1
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                pct = done * 100 // total
                if pct // 5 != last // 5:
                    last = pct
                    print(f"   {pct} %  ({done >> 20} de {total >> 20} MB)", flush=True)


def install_voice() -> str:
    """Copia la voz en español que trae el instalador y devuelve la ruta del modelo (o \"\")."""
    dest = paths.data_dir() / "models" / "piper"
    dest.mkdir(parents=True, exist_ok=True)
    src = app_dir() / "voices"
    if src.is_dir():
        for f in src.iterdir():
            if f.is_file() and not (dest / f.name).exists():
                shutil.copy2(f, dest / f.name)
    found = sorted(dest.glob("*.onnx"))
    return str(found[0]) if found else ""


def install_whisper(name: str) -> None:
    target = paths.data_dir() / "models" / "whisper" / name
    if (target / "model.bin").is_file():
        return
    say(f"Descargando el modelo del micrófono ({name})...")
    try:
        from faster_whisper import download_model
        download_model(name, output_dir=str(target))
    except Exception as e:  # noqa: BLE001 - es opcional: se reintenta al usar el micrófono
        warn(f"No pude descargar el modelo del micrófono ahora ({e}). ARK AI lo intentará al usar el micrófono.")


def install_ollama() -> None:
    if ollama_local.installed():
        ok("Ollama ya estaba instalado")
        return
    root = ollama_local.root()
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / "ollama-download.zip"
    say("Descargando Ollama...")
    _download(OLLAMA_URL, tmp)
    say("Descomprimiendo Ollama...")
    with zipfile.ZipFile(tmp) as z:
        z.extractall(root)
    tmp.unlink(missing_ok=True)
    if not ollama_local.installed():
        nested = next(root.rglob("ollama.exe"), None)  # por si el .zip trae una carpeta intermedia
        if nested is None:
            raise RuntimeError("El archivo de Ollama no trae ollama.exe.")
        for item in nested.parent.iterdir():
            shutil.move(str(item), str(root / item.name))
    ok("Ollama instalado")


def configure(piper_model: str, whisper: str, model: str) -> None:
    """Rellena solo lo que está vacío: si ya tenías otro cerebro o modelo, no se cambia."""
    from ark_ai.config.settings import Settings
    from ark_ai.memory.db import Database

    db = Database(paths.db_path())
    db.migrate()
    s = Settings(db)
    updates: dict = {"base_urls": {"ollama": ollama_local.BUNDLED_URL}, "stt_model": whisper}
    if not s.get("provider"):
        updates["provider"] = "ollama"
    if s.get("provider") in ("", "ollama") and not (s.get("models") or {}).get("ollama"):
        updates["models"] = {**(s.get("models") or {}), "ollama": model}
    if piper_model:
        if not s.get("piper_model"):
            updates["piper_model"] = piper_model
        updates["tts_enabled"] = True
    s.update(updates)
    db.close()


def _api(path: str, payload: dict | None = None, timeout: float = 30.0):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # es local: nunca por un proxy
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(ollama_local.BUNDLED_URL + path, data=data,
                                 headers={"Content-Type": "application/json"})
    return opener.open(req, timeout=timeout)


def has_model(model: str) -> bool:
    with _api("/api/tags") as r:
        return any(m.get("name") == model for m in json.load(r).get("models", []))


def pull_model(model: str) -> None:
    say(f"Descargando el modelo de IA {model} (unos 3,4 GB; si se corta, vuelve a ejecutar el instalador)...")
    last = -1
    with _api("/api/pull", {"model": model, "stream": True}, timeout=300) as r:
        for raw in r:
            if not raw.strip():
                continue
            msg = json.loads(raw)
            if msg.get("error"):
                raise RuntimeError(msg["error"])
            total, done = int(msg.get("total") or 0), int(msg.get("completed") or 0)
            if total:
                pct = done * 100 // total
                if pct // 5 != last // 5:
                    last = pct
                    print(f"   {pct} %  ({done >> 20} de {total >> 20} MB)", flush=True)
            elif msg.get("status"):
                print(f"   {msg['status']}", flush=True)


def run(model: str | None = None, whisper: str = "base", pause_on_error: bool = False) -> int:
    if os.name != "nt":
        print("«ark-ai setup» es solo para Windows. En Linux usa: bash install.sh")
        return 1
    model = model or os.environ.get("ARK_MODEL") or DEFAULT_MODEL
    try:
        paths.ensure_private_dir(paths.data_dir())
        say("Copiando la voz en español...")
        piper = install_voice()
        install_whisper(whisper)
        install_ollama()
        configure(piper, whisper, model)
        if not ollama_local.ensure_running(wait=30.0):
            raise RuntimeError(f"Ollama no arrancó (registro: {ollama_local.root() / 'ollama.log'}).")
        try:
            if has_model(model):
                ok(f"El modelo {model} ya estaba descargado")
            else:
                for attempt in range(3):
                    try:
                        pull_model(model)
                        break
                    except (urllib.error.URLError, OSError, RuntimeError) as e:
                        warn(f"Falló la descarga ({e}); reintentando...")
                        time.sleep(3)
                        if attempt == 2:
                            raise
        finally:
            ollama_local.stop()
        ok("Todo listo. Abre ARK AI desde el menú Inicio.")
        return 0
    except Exception as e:  # noqa: BLE001
        warn(f"La preparación se detuvo: {e}")
        warn("Revisa tu conexión y vuelve a ejecutar «Completar instalación de ARK AI» del menú Inicio.")
        if pause_on_error:
            try:
                input("Pulsa Enter para cerrar...")
            except EOFError:
                pass
        return 1
