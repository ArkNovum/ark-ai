"""Protocolo local: un objeto JSON por línea.

Cliente -> servidor : {"id": 1, "type": "chat", ...datos...}   ("id" y "type" están reservados)
Servidor -> cliente : {"type": "response", "id": 1, "ok": true, "data": {...}}
                      {"type": "event", "name": "token", "data": {...}}
"""
from __future__ import annotations

import json
from typing import Any

MAX_LINE = 1 << 20  # 1 MiB por mensaje


class ProtocolError(Exception):
    pass


def encode(msg: dict[str, Any]) -> bytes:
    return json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"


def decode(line: bytes) -> dict[str, Any]:
    try:
        msg = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ProtocolError("JSON no válido") from e
    if not isinstance(msg, dict):
        raise ProtocolError("El mensaje debe ser un objeto JSON")
    return msg
