"""Personalidad editable en cualquier momento, con historial de versiones."""
from __future__ import annotations

import re

from ark_ai.core.prompt import LANGUAGES, TONE_IDS
from ark_ai.memory.db import Database, utcnow

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
LIMITS = {"assistant_name": 40, "user_call_name": 40, "personality": 2000, "rules": 2000}


class PersonalityError(ValueError):
    pass


def _clean(text: str, limit: int, field: str, required: bool = False) -> str:
    text = _CTRL.sub("", (text or "")).strip()
    if required and not text:
        raise PersonalityError(f"Falta: {field}.")
    if len(text) > limit:
        raise PersonalityError(f"'{field}' es demasiado largo (máximo {limit} caracteres).")
    return text


class PersonalityStore:
    FIELDS = ("assistant_name", "user_call_name", "tone", "personality", "rules", "language")

    def __init__(self, db: Database):
        self.db = db

    def current(self) -> dict | None:
        row = self.db.query_one("SELECT * FROM personality_versions ORDER BY version DESC LIMIT 1")
        return dict(row) if row else None

    def versions(self) -> list[dict]:
        rows = self.db.query("SELECT * FROM personality_versions ORDER BY version DESC LIMIT 50")
        return [dict(r) for r in rows]

    def save(self, fields: dict) -> dict:
        cur = self.current() or {}
        merged = {k: fields.get(k, cur.get(k, "")) for k in self.FIELDS}
        clean = {
            "assistant_name": _clean(merged["assistant_name"], LIMITS["assistant_name"], "nombre del asistente", True),
            "user_call_name": _clean(merged["user_call_name"], LIMITS["user_call_name"], "cómo te llama", True),
            "tone": merged["tone"] if merged["tone"] in TONE_IDS else "cercano",
            "personality": _clean(merged["personality"], LIMITS["personality"], "personalidad"),
            "rules": _clean(merged["rules"], LIMITS["rules"], "reglas"),
            "language": merged["language"] if merged["language"] in ("auto", *LANGUAGES) else "auto",
        }
        if cur and all(cur.get(k) == v for k, v in clean.items()):
            return cur  # sin cambios: no se crea una versión nueva
        with self.db.transaction():
            row = self.db.query_one("SELECT COALESCE(MAX(version), 0) AS v FROM personality_versions")
            version = int(row["v"]) + 1
            self.db.execute(
                "INSERT INTO personality_versions(version, assistant_name, user_call_name, tone,"
                " personality, rules, language, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (version, clean["assistant_name"], clean["user_call_name"], clean["tone"],
                 clean["personality"], clean["rules"], clean["language"], utcnow()),
            )
        return self.current()  # type: ignore[return-value]

    def restore(self, version: int) -> dict:
        row = self.db.query_one("SELECT * FROM personality_versions WHERE version=?", (int(version),))
        if not row:
            raise PersonalityError("Esa versión no existe.")
        old = dict(row)
        return self.save({k: old[k] for k in self.FIELDS})  # restaurar crea una versión nueva
