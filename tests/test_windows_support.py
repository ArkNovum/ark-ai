"""Pruebas de la capa de compatibilidad con Windows que se pueden ejecutar en cualquier sistema.

La conexión de Windows (puerto TCP local + clave) se simula en Linux forzando IS_WIN en los módulos de IPC.
"""
from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ark_ai import hostos
from ark_ai.ipc import client, server, winconn


class WindowsIpcTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "run" / "ipc.sock"
        self.patches = [mock.patch.object(server, "IS_WIN", True), mock.patch.object(client, "IS_WIN", True)]
        for p in self.patches:
            p.start()

        async def handler(msg, conn):
            return {"echo": msg.get("text")}

        self.server = server.IPCServer(self.path, handler)
        await self.server.start()

    async def asyncTearDown(self):
        await self.server.stop()
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    async def test_info_file_has_local_port_and_token(self):
        port, token = winconn.read_info(self.path)
        self.assertGreater(port, 0)
        self.assertEqual(len(token), 64)

    async def test_client_with_token_works(self):
        c = client.AsyncClient(self.path)
        await c.connect()
        self.assertEqual(await c.call("ping", text="hola"), {"echo": "hola"})
        await c.close()

    async def test_connection_without_valid_token_is_dropped(self):
        port, _ = winconn.read_info(self.path)
        for first_line in (b'{"auth":"mala"}\n', b'{"id":1,"type":"ping"}\n', b"basura\n"):
            r, w = await asyncio.open_connection(winconn.HOST, port)
            w.write(first_line)
            await w.drain()
            self.assertEqual(await asyncio.wait_for(r.read(), 3), b"")  # el cerebro cierra sin responder
            w.close()

    async def test_second_server_detects_running_one(self):
        other = server.IPCServer(self.path, lambda m, c: None)
        with self.assertRaises(server.AlreadyRunning):
            await other.start()

    async def test_stale_info_file_is_replaced(self):
        await self.server.stop()
        self.path.write_text(json.dumps({"port": 1, "token": "x"}), encoding="utf-8")  # puerto sin dueño
        again = server.IPCServer(self.path, lambda m, c: None)
        await again.start()
        self.assertNotEqual(winconn.read_info(self.path)[0], 1)
        await again.stop()
        self.server = server.IPCServer(self.path, lambda m, c: None)
        await self.server.start()


class HostOsTests(unittest.TestCase):
    def test_self_command_from_source(self):
        cmd = hostos.self_command("daemon")
        self.assertEqual(cmd[1:], ["-m", "ark_ai", "daemon"])

    def test_self_command_when_frozen(self):
        with mock.patch.object(hostos, "FROZEN", True):
            self.assertEqual(hostos.self_command("orb")[1:], ["orb"])

    def test_read_info_rejects_garbage(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x"
            self.assertIsNone(winconn.read_info(p))
            p.write_text("no es json", encoding="utf-8")
            self.assertIsNone(winconn.read_info(p))

    def test_run_module_runs_python_modules(self):
        from ark_ai import cli
        with mock.patch("runpy.run_module") as run:
            self.assertEqual(cli.main(["_run-module", "piper_tts", "-m", "voz.onnx"]), 0)
        run.assert_called_once_with("piper_tts", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    unittest.main()
