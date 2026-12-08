"""Conexión de las ventanas con el cerebro (daemon) por el socket local."""
from __future__ import annotations

import json
import os
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QAbstractSocket, QLocalSocket, QTcpSocket

from ark_ai import paths
from ark_ai.hostos import IS_WIN
from ark_ai.ipc import launcher, winconn

ENV_KEYS = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_SESSION_TYPE",
            "XDG_CURRENT_DESKTOP", "DBUS_SESSION_BUS_ADDRESS")

Callback = Callable[[bool, Any], None]  # (ok, datos_o_mensaje_de_error)


class DaemonClient(QObject):
    event = Signal(str, dict)   # (nombre, datos)
    connected = Signal()
    disconnected = Signal()
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None, spawn: bool = True):
        super().__init__(parent)
        self._spawn = spawn
        self._sock = QTcpSocket(self) if IS_WIN else QLocalSocket(self)
        self._buf = b""
        self._pending: dict[int, Callback | None] = {}
        self._next = 1
        self._attempts = 0
        self._spawned = False
        self._connecting = False
        self._closing = False
        self._token = ""
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(self._try_connect)
        self._sock.connected.connect(self._on_connected)
        self._sock.readyRead.connect(self._on_ready)
        self._sock.disconnected.connect(self._on_disconnected)
        self._sock.errorOccurred.connect(self._on_error)

    # ---------------------------------------------------------- conexión
    def start(self) -> None:
        self._attempts = 0
        self._try_connect()

    def _try_connect(self) -> None:
        self._connecting = True
        self._sock.abort()
        if IS_WIN:
            info = winconn.read_info(paths.socket_path())
            if info is None:  # el cerebro todavía no escribió su puerto
                self._on_error(None)
                return
            self._token = info[1]
            self._sock.connectToHost(winconn.HOST, info[0])
        else:
            self._sock.connectToServer(str(paths.socket_path()))

    def _on_connected(self) -> None:
        if IS_WIN:
            self._sock.write(winconn.auth_line(self._token))  # el cerebro exige la clave como primera línea
        self._connecting = False
        self._attempts = 0
        env = {k: os.environ[k] for k in ENV_KEYS if k in os.environ}
        self.call("hello", None, env=env)
        self.connected.emit()

    def _on_error(self, _err) -> None:
        if not self._connecting:
            return
        self._attempts += 1
        if self._spawn and self._attempts == 2 and not self._spawned:
            launcher.spawn_daemon()  # el cerebro no estaba vivo: se inicia en segundo plano
            self._spawned = True
        if self._attempts > 80:  # ~20 segundos
            self._connecting = False
            self.failed.emit("No pude conectar con el cerebro de ARK AI. Prueba 'ark-ai doctor' en una terminal.")
            return
        self._retry.start(250)

    def _on_disconnected(self) -> None:
        pending, self._pending = list(self._pending.values()), {}
        for cb in pending:
            if cb:
                self._later(lambda cb=cb: cb(False, "Se perdió la conexión con ARK AI."))
        self.disconnected.emit()
        if not self._closing:
            self._attempts = 0
            self._retry.start(1000)  # intenta reconectar (y reiniciar el cerebro si hace falta)

    def close(self) -> None:
        self._closing = True
        self._retry.stop()
        self._sock.abort()

    @property
    def is_connected(self) -> bool:
        if IS_WIN:
            return self._sock.state() == QAbstractSocket.SocketState.ConnectedState
        return self._sock.state() == QLocalSocket.LocalSocketState.ConnectedState

    # ------------------------------------------------------------ mensajes
    @staticmethod
    def _later(fn: Callable[[], None]) -> None:
        """Ejecuta fn en la siguiente vuelta del bucle de eventos, nunca dentro de readyRead.

        Qt NO vuelve a emitir readyRead mientras un manejador suyo sigue ejecutándose. Si un callback abre
        un diálogo con exec() (bucle anidado), el cliente dejaría de procesar TODAS las respuestas del
        cerebro y la interfaz se quedaría esperando para siempre. QTimer(0) conserva el orden (FIFO).
        """
        QTimer.singleShot(0, fn)

    def call(self, type_: str, callback: Callback | None = None, **data: Any) -> None:
        if "id" in data or "type" in data:
            raise ValueError("'id' y 'type' están reservados por el protocolo")
        if not self.is_connected:
            if callback:
                callback(False, "Sin conexión con ARK AI.")
            return
        rid = self._next
        self._next += 1
        self._pending[rid] = callback
        line = json.dumps({"id": rid, "type": type_, **data}, ensure_ascii=False).encode("utf-8") + b"\n"
        self._sock.write(line)

    def _on_ready(self) -> None:
        self._buf += bytes(self._sock.readAll())
        while b"\n" in self._buf:
            line, _, self._buf = self._buf.partition(b"\n")
            if not line.strip():
                continue
            try:
                msg = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if msg.get("type") == "response":
                cb = self._pending.pop(msg.get("id"), None)
                if cb:
                    ok = bool(msg.get("ok"))
                    data = msg.get("data") if ok else msg.get("error", "Error desconocido")
                    self._later(lambda cb=cb, ok=ok, data=data: cb(ok, data))
            elif msg.get("type") == "event":
                name, data = msg.get("name", ""), msg.get("data") or {}
                self._later(lambda name=name, data=data: self.event.emit(name, data))
