"""Base de datos SQLite con migraciones versionadas.

- Cada migración es un archivo NNN_nombre.sql dentro de memory/migrations.
- La versión aplicada se guarda en PRAGMA user_version.
- Cada migración corre dentro de una transacción: o se aplica completa o nada.
"""
from __future__ import annotations

import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Sequence

MIGRATIONS_DIR = Path(__file__).with_name("migrations")


class DatabaseTooNew(Exception):
    """La base de datos fue creada por una versión más nueva del programa."""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            # Se crea ya con permisos 600: solo el dueño puede leerla.
            os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=5000")

    # ---------------------------------------------------------- migraciones
    def schema_version(self) -> int:
        return int(self.conn.execute("PRAGMA user_version").fetchone()[0])

    def latest_version(self) -> int:
        nums = [int(f.name[:3]) for f in MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")]
        return max(nums) if nums else 0

    def migrate(self) -> int:
        current = self.schema_version()
        if current > self.latest_version():
            raise DatabaseTooNew(
                f"La base de datos es de una versión más nueva ({current}). Actualiza ARK AI."
            )
        for f in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")):
            n = int(f.name[:3])
            if n <= current:
                continue
            sql = f.read_text(encoding="utf-8")
            with self.lock:
                try:
                    self.conn.executescript(
                        f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version={n};\nCOMMIT;"
                    )
                except Exception:
                    if self.conn.in_transaction:
                        self.conn.execute("ROLLBACK")
                    raise
            current = n
        return current

    # ------------------------------------------------------------- consultas
    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, params)
            return cur.lastrowid or 0

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        with self.lock:
            return self.conn.execute(sql, params).fetchone()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            else:
                self.conn.execute("COMMIT")

    def integrity_check(self) -> str:
        return str(self.query_one("PRAGMA integrity_check")[0])

    def wipe(self) -> None:
        """Borra TODOS los datos de usuario (se usa en 'restablecer datos')."""
        tables = [
            r["name"]
            for r in self.query(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        with self.transaction():
            for t in tables:
                safe = re.sub(r"[^A-Za-z0-9_]", "", t)
                self.conn.execute(f'DELETE FROM "{safe}"')
        self.conn.execute("VACUUM")

    def close(self) -> None:
        with self.lock:
            self.conn.close()
