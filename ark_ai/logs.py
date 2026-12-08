"""Registro de eventos del daemon. Se censuran claves y nunca se guardan mensajes del chat."""
from __future__ import annotations

import logging
import logging.handlers
import os

from ark_ai import paths
from ark_ai.security.audit import redact


class _RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        return True


def setup(to_file: bool = True, level: int = logging.INFO) -> None:
    root = logging.getLogger("ark_ai")
    root.setLevel(level)
    root.handlers.clear()
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    if to_file:
        log_path = paths.ensure_private_dir(paths.data_dir()) / "ark-ai.log"
        os.close(os.open(log_path, os.O_CREAT | os.O_RDWR, 0o600))
        h: logging.Handler = logging.handlers.RotatingFileHandler(log_path, maxBytes=512_000, backupCount=2)
    else:
        h = logging.StreamHandler()
    h.setFormatter(fmt)
    h.addFilter(_RedactFilter())
    root.addHandler(h)
