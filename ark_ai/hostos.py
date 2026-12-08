"""Diferencias entre sistemas (Linux / Windows) en un solo sitio, para que el resto del código no las repita."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

IS_WIN = sys.platform == "win32"
FROZEN = bool(getattr(sys, "frozen", False))  # True dentro del programa empaquetado con PyInstaller

# En Windows no existe O_NOFOLLOW y los archivos se abren en modo texto salvo que se pida O_BINARY
# (sin él, os.fdopen(fd, "wb") cambiaría \n por \r\n y corrompería imágenes y audio).
O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
O_BINARY = getattr(os, "O_BINARY", 0)


def self_command(*args: str) -> list[str]:
    """Comando para volver a lanzar ARK AI (desde el código fuente o desde el .exe instalado)."""
    if FROZEN:
        return [sys.executable, *args]
    return [sys.executable, "-m", "ark_ai", *args]


def detached_kwargs() -> dict:
    """Argumentos de subprocess para un proceso que debe seguir vivo aunque el que lo lanzó se cierre."""
    if IS_WIN:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
                | subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def hidden_kwargs() -> dict:
    """Evita que aparezca una ventana de consola al lanzar programas auxiliares (solo Windows)."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WIN else {}


def app_dir() -> Path:
    """Carpeta donde está instalado el programa (con el .exe) o la raíz del código fuente."""
    if FROZEN:
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent
