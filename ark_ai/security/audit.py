"""Registro de auditoría local: qué herramientas se ejecutaron (sin secretos)."""
from __future__ import annotations

import re

from ark_ai.memory.db import Database, utcnow

_SECRET_PATTERNS = [
    re.compile(p)
    for p in (
        r"sk-ant-[A-Za-z0-9_\-]{10,}",
        r"sk-[A-Za-z0-9_\-]{16,}",
        r"xai-[A-Za-z0-9_\-]{16,}",
        r"AIza[0-9A-Za-z_\-]{20,}",
        r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}",
        r"(?i)(api[_-]?key|token|password|passwd|secret)\s*[:=]\s*\S+",
    )
]


def redact(text: str) -> str:
    for pat in _SECRET_PATTERNS:
        text = pat.sub("[SECRETO]", text)
    return text


class Audit:
    MAX_ROWS = 5000

    def __init__(self, db: Database):
        self.db = db

    def record(self, tool: str, level: str, summary: str, outcome: str) -> None:
        self.db.execute(
            "INSERT INTO audit_log(ts, tool, level, summary, outcome) VALUES (?,?,?,?,?)",
            (utcnow(), tool, level, redact(summary)[:400], redact(outcome)[:200]),
        )
        self.db.execute(
            "DELETE FROM audit_log WHERE id <= (SELECT MAX(id) FROM audit_log) - ?",
            (self.MAX_ROWS,),
        )

    def recent(self, n: int = 50) -> list[dict]:
        rows = self.db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (n,))
        return [dict(r) for r in rows]
