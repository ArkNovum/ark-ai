"""Arranca el cerebro (daemon) en segundo plano si todavía no está vivo."""
from __future__ import annotations

import socket
import subprocess
import time

from ark_ai import paths
from ark_ai.hostos import IS_WIN, detached_kwargs, self_command
from ark_ai.ipc import winconn


def daemon_alive() -> bool:
    if IS_WIN:
        info = winconn.read_info(paths.socket_path())
        if info is None:
            return False
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        target: object = (winconn.HOST, info[0])
    else:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        target = str(paths.socket_path())
    s.settimeout(0.5)
    try:
        s.connect(target)
        return True
    except OSError:
        return False
    finally:
        s.close()


def spawn_daemon() -> None:
    subprocess.Popen(self_command("daemon"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, **detached_kwargs())


def ensure_daemon(timeout: float = 10.0) -> bool:
    if daemon_alive():
        return True
    spawn_daemon()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if daemon_alive():
            return True
        time.sleep(0.2)
    return False
