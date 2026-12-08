"""Ollama propio que instala install.sh.

El instalador descarga el binario y los modelos dentro de la carpeta de datos de ARK AI. Este módulo
arranca ese Ollama propio (puerto 11435, para no chocar con un Ollama que el usuario ya tenga) cuando
el cerebro se inicia. Si no hay Ollama incluido, no hace nada.
"""
from __future__ import annotations

import logging
import os
import socket
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

from ark_ai import paths
from ark_ai.hostos import IS_WIN, detached_kwargs, hidden_kwargs

log = logging.getLogger("ark_ai.ollama_local")

BUNDLED_PORT = 11435
BUNDLED_URL = f"http://127.0.0.1:{BUNDLED_PORT}"
_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


def root() -> Path:
    return paths.data_dir() / "ollama"


def binary() -> Path:
    return root() / "ollama.exe" if IS_WIN else root() / "bin" / "ollama"


def _pid_file() -> Path:
    return root() / "ollama.pid"


def models_dir() -> Path:
    return root() / "models"


def installed() -> bool:
    return binary().is_file() and os.access(binary(), os.X_OK)


def _listening(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.4):
            return True
    except OSError:
        return False


def ensure_running(base_url: str = BUNDLED_URL, wait: float = 12.0) -> bool:
    """Arranca el Ollama incluido si hace falta. Devuelve True si hay uno respondiendo en `base_url`."""
    if not installed():
        return False
    parsed = urlparse(base_url)
    host, port = parsed.hostname or "127.0.0.1", parsed.port or 11434
    if host not in _LOCAL_HOSTS:
        return False  # el usuario apuntó a otro equipo: no tocamos nada
    if _listening(host, port):
        return True
    env = dict(os.environ, OLLAMA_MODELS=str(models_dir()), OLLAMA_HOST=f"127.0.0.1:{port}",
               OLLAMA_NOHISTORY="1", OLLAMA_KEEP_ALIVE="10m")
    try:
        root().mkdir(parents=True, exist_ok=True)
        with open(root() / "ollama.log", "ab") as logfile:
            proc = subprocess.Popen([str(binary()), "serve"], env=env, stdin=subprocess.DEVNULL, stdout=logfile,
                                    stderr=logfile, **detached_kwargs())
            if IS_WIN:
                _pid_file().write_text(str(proc.pid), encoding="ascii")
    except OSError:
        log.exception("No se pudo iniciar el Ollama incluido")
        return False
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if _listening(host, port):
            return True
        time.sleep(0.3)
    return False


def stop() -> None:
    """Detiene el Ollama incluido (solo el que lanzó ARK AI desde su carpeta)."""
    exe = str(binary())
    try:
        if IS_WIN:  # solo el Ollama que lanzó ARK AI (y sus procesos hijos), nunca otro que tengas abierto
            pid = _pid_file().read_text(encoding="ascii").strip()
            subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], timeout=10, check=False,
                           capture_output=True, **hidden_kwargs())
            _pid_file().unlink(missing_ok=True)
        else:
            subprocess.run(["pkill", "-f", f"{exe} serve"], timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        pass
