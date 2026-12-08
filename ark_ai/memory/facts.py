"""Memoria persistente: hechos que el usuario pidió (o confirmó) recordar."""
from __future__ import annotations

import re

from ark_ai.memory.db import Database, utcnow

MAX_FACT_LEN = 500
MAX_FACTS = 200


class MemoryError_(ValueError):
    pass


class FactStore:
    def __init__(self, db: Database):
        self.db = db

    def add(self, fact: str) -> int:
        fact = re.sub(r"\s+", " ", (fact or "")).strip()
        if not fact:
            raise MemoryError_("El recuerdo está vacío.")
        if len(fact) > MAX_FACT_LEN:
            raise MemoryError_(f"Un recuerdo no puede pasar de {MAX_FACT_LEN} caracteres.")
        count = self.db.query_one("SELECT COUNT(*) AS n FROM memories")["n"]
        if count >= MAX_FACTS:
            raise MemoryError_("La memoria está llena. Borra recuerdos antiguos primero.")
        return self.db.execute(
            "INSERT INTO memories(fact, created_at) VALUES (?, ?)", (fact, utcnow())
        )

    def list(self) -> list[dict]:
        return [dict(r) for r in self.db.query("SELECT id, fact, created_at FROM memories ORDER BY id")]

    def forget(self, memory_id: int) -> bool:
        with self.db.lock:
            cur = self.db.conn.execute("DELETE FROM memories WHERE id = ?", (int(memory_id),))
            return cur.rowcount > 0

    def search(self, query: str, limit: int = 10) -> list[dict]:
        words = [w for w in re.findall(r"\w+", (query or "").lower()) if len(w) > 2]
        rows = self.list()
        if not words:
            return rows[:limit]
        scored = []
        for r in rows:
            low = r["fact"].lower()
            score = sum(1 for w in words if w in low)
            if score:
                scored.append((score, r))
        scored.sort(key=lambda t: -t[0])
        return [r for _, r in scored[:limit]]
