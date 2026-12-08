"""HTTP con la biblioteca estándar (sin dependencias externas).

Las peticiones bloqueantes corren en un hilo y se conectan al bucle asyncio con una
cola; así podemos leer respuestas en streaming (SSE) sin bloquear el programa.
"""
from __future__ import annotations

import asyncio
import http.client
import socket
import ssl
import threading
from typing import AsyncIterator
from urllib.parse import urlsplit

SLEEP = asyncio.sleep  # las pruebas lo reemplazan para no esperar


class NetError(Exception):
    """Fallo de red (sin conexión, tiempo agotado, TLS...)."""


class _PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, ip: str | None, timeout: float):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._ip or self.host, self.port), self.timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, ip: str | None, timeout: float):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self) -> None:
        raw = socket.create_connection((self._ip or self.host, self.port), self.timeout)
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        # La IP puede ser una dirección ya validada; el certificado se verifica contra el dominio.
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


def open_connection(url: str, timeout: float, ip: str | None = None):
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise NetError(f"URL no válida: {url}")
    https = u.scheme == "https"
    port = u.port or (443 if https else 80)
    path = u.path or "/"
    if u.query:
        path += "?" + u.query
    cls = _PinnedHTTPS if https else _PinnedHTTP
    return cls(u.hostname, port, ip, timeout), path


def sync_request(method: str, url: str, headers: dict | None, body: bytes | None,
                 timeout: float, ip: str | None = None):
    conn, path = open_connection(url, timeout, ip)
    hdrs = {"Accept-Encoding": "identity"}
    hdrs.update(headers or {})
    try:
        conn.request(method, path, body=body, headers=hdrs)
        return conn, conn.getresponse()
    except (OSError, http.client.HTTPException, ssl.SSLError) as e:
        _force_close(conn)
        raise NetError(str(e) or e.__class__.__name__) from e


def _force_close(conn) -> None:
    try:
        if conn.sock is not None:
            conn.sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        conn.close()
    except Exception:
        pass


class StreamHandle:
    """Respuesta HTTP leída en streaming."""

    def __init__(self, status, headers, error_body, queue, stop, conn_ref):
        self.status: int = status
        self.headers: dict = headers
        self.error_body: bytes | None = error_body
        self._q = queue
        self._stop = stop
        self._conn_ref = conn_ref

    async def lines(self) -> AsyncIterator[bytes]:
        while True:
            item = await self._q.get()
            kind = item[0]
            if kind == "line":
                yield item[1]
            elif kind == "end":
                return
            else:  # "err"
                raise NetError(str(item[1]) or "conexión interrumpida")

    def close(self) -> None:
        self._stop.set()
        conn = self._conn_ref.get("conn")
        if conn is not None:
            _force_close(conn)


async def open_stream(method: str, url: str, headers: dict | None, body: bytes | None,
                      *, timeout: float = 60.0) -> StreamHandle:
    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    stop = threading.Event()
    ref: dict = {}

    def put(item) -> None:
        try:
            loop.call_soon_threadsafe(q.put_nowait, item)
        except RuntimeError:  # el bucle ya se cerró
            pass

    def worker() -> None:
        try:
            conn, resp = sync_request(method, url, headers, body, timeout)
            ref["conn"] = conn
            ok = resp.status < 400
            put(("head", resp.status, dict(resp.getheaders()), None if ok else resp.read(65536)))
            if ok:
                while not stop.is_set():
                    line = resp.readline()
                    if not line:
                        break
                    put(("line", line))
            put(("end",))
        except BaseException as e:  # noqa: BLE001
            put(("err", e))
        finally:
            conn = ref.get("conn")
            if conn is not None:
                _force_close(conn)

    threading.Thread(target=worker, daemon=True, name="ark-http").start()
    first = await q.get()
    if first[0] == "err":
        raise NetError(str(first[1]) or first[1].__class__.__name__)
    _, status, resp_headers, err_body = first
    return StreamHandle(status, resp_headers, err_body, q, stop, ref)


def _request_bytes(method, url, headers, body, timeout, max_bytes):
    conn, resp = sync_request(method, url, headers, body, timeout)
    try:
        data = resp.read(max_bytes)
        return resp.status, dict(resp.getheaders()), data
    except (OSError, http.client.HTTPException) as e:
        raise NetError(str(e)) from e
    finally:
        _force_close(conn)


async def request_bytes(method: str, url: str, headers: dict | None = None,
                        body: bytes | None = None, *, timeout: float = 20.0,
                        max_bytes: int = 2_000_000):
    """Petición simple (no streaming). Devuelve (status, headers, bytes)."""
    return await asyncio.to_thread(_request_bytes, method, url, headers, body, timeout, max_bytes)
