"""Privacidad de los datos locales: retención automática, exportación y resumen de lo que se guarda."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ark_ai import paths
from ark_ai.memory.db import Database
from ark_ai.hostos import O_BINARY, O_NOFOLLOW


def purge_older_than(db: Database, days: int) -> dict:
    """Borra conversaciones (con sus mensajes) y registros de auditoría con más de `days` días. 0 = no borra nada."""
    if days <= 0:
        return {"conversations": 0, "audit": 0}
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    with db.transaction():
        old = [int(r["id"]) for r in db.query("SELECT id FROM conversations WHERE updated_at < ?", (cutoff,))]
        for cid in old:
            db.execute("DELETE FROM messages WHERE conversation_id=?", (cid,))
            db.execute("DELETE FROM conversations WHERE id=?", (cid,))
        audit = int(db.query_one("SELECT COUNT(*) AS n FROM audit_log WHERE ts < ?", (cutoff,))["n"])
        db.execute("DELETE FROM audit_log WHERE ts < ?", (cutoff,))
    return {"conversations": len(old), "audit": audit}


def summary(db: Database) -> dict:
    """Qué hay guardado y dónde (nunca incluye claves)."""
    def count(table: str) -> int:
        row = db.query_one(f"SELECT COUNT(*) AS n FROM {table}")  # nombres fijos, no vienen del usuario
        return int(row["n"]) if row else 0

    return {
        "conversations": count("conversations"), "messages": count("messages"),
        "memories": count("memories"), "audit_entries": count("audit_log"),
        "data_folder": str(paths.data_dir()), "config_folder": str(paths.config_dir()),
        "database": str(paths.db_path()),
    }


def export_all(db: Database, dest: Path) -> Path:
    """Exporta TUS datos (conversaciones, memorias, auditoría) a un JSON privado (0600). Las claves de API no se exportan."""
    data = {
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "conversations": [
            {**dict(c), "messages": [dict(m) for m in db.query(
                "SELECT role, content, created_at FROM messages WHERE conversation_id=? ORDER BY id", (c["id"],))]}
            for c in db.query("SELECT id, title, created_at, updated_at FROM conversations ORDER BY id")],
        "memories": [dict(r) for r in db.query("SELECT * FROM memories ORDER BY id")],
        "audit_log": [dict(r) for r in db.query("SELECT ts, tool, level, summary, outcome FROM audit_log ORDER BY id")],
    }
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | (O_NOFOLLOW | O_BINARY), 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    return dest
