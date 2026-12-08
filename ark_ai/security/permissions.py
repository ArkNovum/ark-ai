"""Niveles de permiso y confirmación explícita del usuario.

- READ   : solo lectura (se ejecuta sin preguntar, dentro de las carpetas permitidas).
- WRITE  : modifica archivos o memoria  -> SIEMPRE pide confirmación.
- SYSTEM : actúa sobre el equipo        -> SIEMPRE pide confirmación.
"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from enum import Enum
from typing import Callable


class Level(str, Enum):
    READ = "read"
    WRITE = "write"
    SYSTEM = "system"


@dataclass
class Decision:
    allow: bool
    path: str | None = None  # ubicación distinta elegida por el usuario en el cuadro de confirmación


class ConfirmationBroker:
    def __init__(
        self,
        broadcast: Callable[[str, dict], None],
        has_clients: Callable[[], bool],
        timeout: float = 120.0,
    ):
        self._broadcast = broadcast
        self._has_clients = has_clients
        self._timeout = timeout
        self._pending: dict[str, asyncio.Future] = {}

    async def ask(self, tool: str, level: str, summary: str, details: str = "", warning: str = "",
                  info: dict | None = None) -> bool:
        """Pregunta al usuario. Sin interfaz conectada o sin respuesta = NO."""
        return (await self.ask_decision(tool, level, summary, details, warning, info)).allow

    async def ask_decision(self, tool: str, level: str, summary: str, details: str = "",
                           warning: str = "", info: dict | None = None) -> Decision:
        """Como `ask`, pero devuelve también la ubicación que el usuario haya elegido.

        `info` (opcional) enseña al usuario el destino exacto: path, folder, overwrite, preview, can_change_path.
        """
        if not self._has_clients():
            return Decision(False)
        rid = uuid.uuid4().hex[:12]
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        self._broadcast(
            "confirm_request",
            {"id": rid, "tool": tool, "level": level, "summary": summary,
             "details": details, "warning": warning, "info": info or {}},
        )
        try:
            res = await asyncio.wait_for(fut, self._timeout)
            return res if isinstance(res, Decision) else Decision(bool(res))
        except asyncio.TimeoutError:
            return Decision(False)
        finally:
            self._pending.pop(rid, None)
            self._broadcast("confirm_resolved", {"id": rid})

    def resolve(self, request_id: str, allow: bool, path: str | None = None) -> bool:
        fut = self._pending.get(request_id)
        if fut and not fut.done():
            fut.set_result(Decision(bool(allow), path if isinstance(path, str) and path.strip() else None))
            return True
        return False

    def deny_all(self) -> None:
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_result(Decision(False))
