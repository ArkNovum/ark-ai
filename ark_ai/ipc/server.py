"""Servidor IPC por socket Unix (sin puertos de red).

Seguridad:
- carpeta 700 + socket 600
- en cada conexión se comprueba el UID del proceso que se conecta (SO_PEERCRED)
- límite de tamaño por mensaje
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import secrets
import socket
import struct
from pathlib import Path
from typing import Any, Awaitable, Callable

from ark_ai import paths
from ark_ai.hostos import IS_WIN
from ark_ai.ipc import winconn
from ark_ai.ipc.protocol import MAX_LINE, ProtocolError, decode, encode

log = logging.getLogger("ark_ai.ipc")


class AlreadyRunning(Exception):
    pass


class RequestError(Exception):
    """Error 'normal' de una petición: el mensaje se le muestra al usuario."""


class Connection:
    def __init__(self, writer: asyncio.StreamWriter):
        self.writer = writer
        self.hello_done = False

    def send(self, obj: dict) -> None:
        if self.writer.is_closing():
            return
        # Cliente que no lee: se corta para no acumular memoria sin límite.
        if self.writer.transport.get_write_buffer_size() > 4 * 1024 * 1024:
            self.writer.close()
            return
        self.writer.write(encode(obj))


Handler = Callable[[dict, Connection], Awaitable[Any]]


class IPCServer:
    def __init__(self, path: Path, handler: Handler):
        self.path = Path(path)
        self._handler = handler
        self._server: asyncio.AbstractServer | None = None
        self.connections: set[Connection] = set()
        self._tasks: set[asyncio.Task] = set()
        self._token = ""

    @staticmethod
    def _peer_uid(writer: asyncio.StreamWriter) -> int | None:
        sock = writer.get_extra_info("socket")
        try:
            creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            return struct.unpack("3i", creds)[1]
        except (OSError, AttributeError):
            return None

    async def _start_windows(self) -> None:
        info = winconn.read_info(self.path)
        if info:
            try:  # ¿hay otro cerebro vivo en ese puerto?
                _, w = await asyncio.wait_for(asyncio.open_connection(winconn.HOST, info[0]), 1.0)
                w.close()
                raise AlreadyRunning("ARK AI ya está en ejecución.")
            except (ConnectionRefusedError, asyncio.TimeoutError, OSError):
                pass
        self._token = secrets.token_hex(32)
        self._server = await asyncio.start_server(self._on_client, winconn.HOST, 0, limit=MAX_LINE)
        port = self._server.sockets[0].getsockname()[1]
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"port": port, "token": self._token}), encoding="utf-8")
        os.replace(tmp, self.path)

    async def start(self) -> None:
        paths.ensure_private_dir(self.path.parent)
        if IS_WIN:
            await self._start_windows()
            return
        if self.path.exists() or self.path.is_symlink():
            try:  # ¿hay otro daemon vivo en ese socket?
                _, w = await asyncio.wait_for(asyncio.open_unix_connection(str(self.path)), 1.0)
                w.close()
                raise AlreadyRunning("ARK AI ya está en ejecución.")
            except (ConnectionRefusedError, FileNotFoundError, asyncio.TimeoutError, OSError):
                self.path.unlink(missing_ok=True)  # socket viejo sin dueño
        old = os.umask(0o177)
        try:
            self._server = await asyncio.start_unix_server(self._on_client, path=str(self.path), limit=MAX_LINE)
        finally:
            os.umask(old)
        os.chmod(self.path, 0o600)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
        for c in list(self.connections):
            c.writer.close()
        for t in list(self._tasks):
            t.cancel()
        if self._server:
            await self._server.wait_closed()
        self.path.unlink(missing_ok=True)

    def broadcast(self, name: str, data: dict) -> None:
        msg = {"type": "event", "name": name, "data": data}
        for c in list(self.connections):
            c.send(msg)

    def has_clients(self) -> bool:
        return bool(self.connections)

    async def _authenticate_windows(self, reader: asyncio.StreamReader) -> bool:
        try:
            line = await asyncio.wait_for(reader.readline(), 5.0)
        except (asyncio.TimeoutError, asyncio.LimitOverrunError, ValueError, ConnectionError):
            return False
        if not line:  # alguien solo comprobaba si el cerebro está vivo
            return False
        try:
            token = str(json.loads(line.decode("utf-8")).get("auth", ""))
        except (UnicodeDecodeError, ValueError, AttributeError):
            return False
        return hmac.compare_digest(token, self._token)

    async def _on_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if IS_WIN:
            if not await self._authenticate_windows(reader):
                writer.close()
                return
        else:
            uid = self._peer_uid(writer)
            if uid is None or uid != os.getuid():
                log.warning("conexión rechazada (uid %s)", uid)
                writer.close()
                return
        conn = Connection(writer)
        self.connections.add(conn)
        try:
            while True:
                try:
                    line = await reader.readline()
                except (asyncio.LimitOverrunError, ValueError):
                    log.warning("mensaje demasiado grande: se cierra la conexión")
                    break
                if not line:
                    break
                task = asyncio.create_task(self._dispatch(line, conn))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        except (ConnectionResetError, BrokenPipeError):
            pass
        finally:
            self.connections.discard(conn)
            writer.close()

    async def _dispatch(self, line: bytes, conn: Connection) -> None:
        rid = None
        try:
            msg = decode(line)
            rid = msg.get("id")
            data = await self._handler(msg, conn)
            conn.send({"type": "response", "id": rid, "ok": True, "data": data})
        except ProtocolError as e:
            conn.send({"type": "response", "id": rid, "ok": False, "error": str(e)})
        except RequestError as e:
            conn.send({"type": "response", "id": rid, "ok": False, "error": str(e)})
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("error interno atendiendo %r", line[:100])
            conn.send({"type": "response", "id": rid, "ok": False, "error": "Error interno del asistente."})
