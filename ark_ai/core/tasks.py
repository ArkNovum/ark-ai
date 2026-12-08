"""Tareas con estado explícito.

Si el programa se cierra a mitad de una tarea, al volver a abrir esa tarea queda como
'interrumpida'. NUNCA se vuelve a ejecutar sola: solo se le avisa al usuario.
"""
from __future__ import annotations

from ark_ai.memory.db import Database, utcnow


class TaskManager:
    def __init__(self, db: Database):
        self.db = db

    def recover_interrupted(self) -> int:
        with self.db.lock:
            cur = self.db.conn.execute(
                "UPDATE tasks SET status='interrupted', updated_at=? WHERE status IN ('running','pending')",
                (utcnow(),))
            return cur.rowcount

    def start(self, kind: str, detail: str = "") -> int:
        now = utcnow()
        return self.db.execute(
            "INSERT INTO tasks(kind, status, detail, created_at, updated_at) VALUES (?, 'running', ?, ?, ?)",
            (kind, detail[:200], now, now))

    def finish(self, task_id: int, status: str = "done", detail: str = "") -> None:
        if status not in ("done", "failed"):
            raise ValueError(status)
        self.db.execute("UPDATE tasks SET status=?, detail=CASE WHEN ?='' THEN detail ELSE ? END, updated_at=? WHERE id=?",
                        (status, detail[:200], detail[:200], utcnow(), task_id))

    def unacknowledged_interrupted(self) -> list[dict]:
        rows = self.db.query("SELECT id, kind, detail, updated_at FROM tasks WHERE status='interrupted' AND acknowledged=0")
        return [dict(r) for r in rows]

    def acknowledge(self) -> None:
        self.db.execute("UPDATE tasks SET acknowledged=1 WHERE status='interrupted'")
