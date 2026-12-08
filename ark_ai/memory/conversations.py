"""Historial de conversaciones (solo texto de usuario y asistente)."""
from __future__ import annotations

from ark_ai.memory.db import Database, utcnow


class Conversations:
    def __init__(self, db: Database):
        self.db = db
        # Completa el resumen de historiales previos al activar esta versión.
        for row in db.query("SELECT id FROM conversations WHERE summary = ''"):
            self.refresh_summary(int(row["id"]))

    def create(self, title: str = "") -> int:
        now = utcnow()
        return self.db.execute(
            "INSERT INTO conversations(title, created_at, updated_at) VALUES (?, ?, ?)",
            (title[:80], now, now),
        )

    def exists(self, cid: int) -> bool:
        return self.db.query_one("SELECT 1 FROM conversations WHERE id=?", (cid,)) is not None

    def list(self, limit: int = 100) -> list[dict]:
        rows = self.db.query(
            "SELECT id, title, created_at, updated_at FROM conversations "
            "ORDER BY updated_at DESC, id DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in rows]

    def messages(self, cid: int) -> list[dict]:
        rows = self.db.query(
            "SELECT id, role, content, created_at, source FROM messages WHERE conversation_id=? ORDER BY id",
            (cid,),
        )
        return [dict(r) for r in rows]

    def add_message(self, cid: int, role: str, content: str, source: str = "chat") -> int:
        now = utcnow()
        with self.db.transaction():
            mid = self.db.execute(
                "INSERT INTO messages(conversation_id, role, content, created_at, source) VALUES (?,?,?,?,?)",
                (cid, role, content, now, source),
            )
            self.db.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, cid))
            row = self.db.query_one("SELECT title FROM conversations WHERE id=?", (cid,))
            if row and not row["title"] and role == "user":
                self.db.execute(
                    "UPDATE conversations SET title=? WHERE id=?",
                    (" ".join(content.split())[:60], cid),
                )
        return mid

    def refresh_summary(self, cid: int, max_chars: int = 2400) -> str:
        """Guarda un resumen extractivo local usando solo los mensajes de esta conversación."""
        rows = self.db.query(
            "SELECT role, content FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT 24",
            (cid,),
        )
        chunks: list[str] = []
        remaining = max_chars
        for row in reversed(rows):
            content = " ".join(row["content"].split())
            if not content:
                continue
            prefix = "Usuario: " if row["role"] == "user" else "ARK AI: "
            piece = prefix + content[:min(500, remaining)]
            if len(piece) > remaining:
                piece = piece[:remaining]
            chunks.append(piece)
            remaining -= len(piece) + 1
            if remaining <= 0:
                break
        summary = "\n".join(chunks)[-max_chars:]
        self.db.execute("UPDATE conversations SET summary=? WHERE id=?", (summary, cid))
        return summary

    def past_summaries(self, exclude: int | None = None, limit: int = 8) -> list[dict]:
        """Resúmenes recientes, obtenidos únicamente del historial de conversaciones."""
        if exclude is None:
            rows = self.db.query(
                "SELECT id, title, summary, updated_at FROM conversations "
                "WHERE summary != '' ORDER BY updated_at DESC, id DESC LIMIT ?", (limit,))
        else:
            rows = self.db.query(
                "SELECT id, title, summary, updated_at FROM conversations "
                "WHERE summary != '' AND id != ? ORDER BY updated_at DESC, id DESC LIMIT ?",
                (exclude, limit))
        return [dict(row) for row in rows]

    def delete(self, cid: int) -> None:
        self.db.execute("DELETE FROM conversations WHERE id=?", (cid,))

    def context(self, cid: int, max_messages: int, max_chars: int = 60000) -> list[dict]:
        """Últimos mensajes para enviar al modelo (limitados por cantidad y tamaño)."""
        rows = self.db.query(
            "SELECT role, content FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?",
            (cid, max_messages),
        )
        out: list[dict] = []
        total = 0
        for r in rows:  # del más nuevo al más viejo
            total += len(r["content"])
            if total > max_chars and out:
                break
            out.append({"role": r["role"], "content": r["content"]})
        out.reverse()
        while out and out[0]["role"] != "user":  # la conversación debe empezar con el usuario
            out.pop(0)
        return out
