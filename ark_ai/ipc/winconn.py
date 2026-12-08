"""Conexión local en Windows: puerto TCP en 127.0.0.1 protegido con una clave aleatoria.

Windows no tiene sockets Unix con permisos. El cerebro escucha SOLO en 127.0.0.1 (nunca en la red), en un puerto
libre, y guarda {"port", "token"} en un archivo dentro de la carpeta privada del usuario. Quien se conecta debe
enviar esa clave como primera línea; sin ella la conexión se corta.
"""
from __future__ import annotations

import json
from pathlib import Path

HOST = "127.0.0.1"


def read_info(path: Path) -> tuple[int, str] | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return int(data["port"]), str(data["token"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def auth_line(token: str) -> bytes:
    return json.dumps({"auth": token}).encode("utf-8") + b"\n"
