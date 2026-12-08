"""Utilidades de prueba: servidor HTTP falso, proveedor falso y carpeta temporal aislada."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ark_ai.providers.base import Provider


class FakeServer:
    """Servidor HTTP local. `responder(method, path, headers, body)` -> (status, headers, bytes)."""

    def __init__(self, responder):
        outer = self
        self.requests: list[dict] = []
        self.responder = responder

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):  # silencio
                pass

            def _do(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                req = {"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body}
                outer.requests.append(req)
                status, headers, data = outer.responder(self.command, self.path, dict(self.headers), body)
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _do

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=lambda: self.httpd.serve_forever(poll_interval=0.02), daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def sse(*events: dict | str) -> bytes:
    out = b""
    for e in events:
        out += b"data: " + (e if isinstance(e, str) else json.dumps(e)).encode() + b"\n\n"
    return out


class IsolatedHome:
    """Mezcla para tests: ARK_AI_HOME apunta a una carpeta temporal (nunca se toca la real)."""

    def setup_home(self):
        self.tmp = tempfile.mkdtemp(prefix="ark")
        self._old = os.environ.get("ARK_AI_HOME")
        os.environ["ARK_AI_HOME"] = self.tmp
        self.work = os.path.join(self.tmp, "work")
        os.makedirs(self.work)

    def teardown_home(self):
        if self._old is None:
            os.environ.pop("ARK_AI_HOME", None)
        else:
            os.environ["ARK_AI_HOME"] = self._old
        shutil.rmtree(self.tmp, ignore_errors=True)


class FakeProvider(Provider):
    id = "fake"
    label = "Falso"

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[dict] = []

    async def stream(self, *, model, system, messages, tools=None):
        self.calls.append({"model": model, "system": system, "messages": [dict(m) for m in messages],
                           "tools": [t.name for t in tools] if tools else []})
        for ev in self.script.pop(0):
            yield ev

    async def list_models(self):
        return ["fake-1", "fake-2"]


async def no_sleep(_):
    return None
