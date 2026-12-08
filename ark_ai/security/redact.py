"""Censura de secretos en el contenido que se envía al modelo (privacidad por defecto).

Si lees un archivo con claves (un .txt con un token, un script con una contraseña), esas claves no
deberían viajar al proveedor de IA ni quedar en el historial. Se sustituyen por un marcador.
"""
from __future__ import annotations

import re

MARK = "[SECRETO CENSURADO]"
_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),                                   # AWS
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),                          # GitHub
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),                        # Slack
    re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b"),                              # OpenAI / Anthropic y similares
    re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}\b"),                             # Google
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b"),  # JWT
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=\-]{20,}"),
]
_ASSIGN = re.compile(
    r"(?im)\b((?:api[_-]?key|secret|token|passw(?:or)?d|contrase[ñn]a|clave|pwd|access[_-]?key)\w*)"
    r"(\s*[:=]\s*)([\"']?)([^\s\"']{6,})(\3)")


def redact_secrets(text: str) -> tuple[str, int]:
    """Devuelve (texto_censurado, cantidad_de_secretos_censurados)."""
    count = 0
    for pat in _PATTERNS:
        text, n = pat.subn(MARK, text)
        count += n
    text, n = _ASSIGN.subn(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}{MARK}{m.group(5)}", text)
    return text, count + n
