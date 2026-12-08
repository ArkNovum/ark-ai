"""Cliente asyncio del socket (lo usan los comandos de terminal y las pruebas)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Callable

from ark_ai.hostos import IS_WIN
from ark_ai.ipc import winconn
from ark_ai.ipc.protocol import MAX_LINE, decode, encode


class ClientError(Exception):
    pass


class AsyncClient:
    def __init__(self, path: Path, on_event: Callable[[str, dict], None] | None = None):
        self.path = Path(path)
        self.on_event = on_event
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._next = 1
        self._task: asyncio.Task | None = None

    async def connect(self) -> None:
        try:
            if IS_WIN:
                info = winconn.read_info(self.path)
                if info is None:
                    raise FileNotFoundError(str(self.path))
                self._reader, self._writer = await asyncio.open_connection(winconn.HOST, info[0], limit=MAX_LINE)
                self._writer.write(winconn.auth_line(info[1]))
                await self._writer.drain()
            else:
                self._reader, self._writer = await asyncio.open_unix_connection(str(self.path), limit=MAX_LINE)
        except (FileNotFoundError, ConnectionRefusedError, OSError) as e:
            raise ClientError("ARK AI no está en ejecución.") from e
        self._task = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        assert self._reader
        try:
            while True:
                line = await self._reader.readline()
                if not line:
                    break
                msg = decode(line)
                if msg.get("type") == "response":
                    fut = self._pending.pop(msg.get("id"), None)
                    if fut and not fut.done():
                        fut.set_result(msg)
                elif msg.get("type") == "event" and self.on_event:
                    self.on_event(msg["name"], msg.get("data", {}))
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(ClientError("Se perdió la conexión con ARK AI."))

    async def call(self, type_: str, timeout: float = 60.0, **data: Any) -> Any:
        assert self._writer
        if "id" in data or "type" in data:
            raise ValueError("Los campos 'id' y 'type' están reservados por el protocolo.")
        rid = self._next
        self._next += 1
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        self._writer.write(encode({"id": rid, "type": type_, **data}))
        await self._writer.drain()
        msg = await asyncio.wait_for(fut, timeout)
        if not msg.get("ok"):
            raise ClientError(msg.get("error", "error desconocido"))
        return msg.get("data")

    async def close(self) -> None:
        if self._writer:
            self._writer.close()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
