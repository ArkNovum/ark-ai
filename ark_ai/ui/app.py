"""Puntos de entrada gráficos: `ark-ai chat` y `ark-ai orb`."""
from __future__ import annotations

import sys

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

from ark_ai import paths
from ark_ai.ui import theme
from ark_ai.ui.chat import ChatWindow
from ark_ai.ui.client import DaemonClient
from ark_ai.ui.orb import OrbWindow, make_icon


def _app() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("ARK AI")
    app.setOrganizationName("ARK NOVUM")
    app.setWindowIcon(make_icon())
    app.setStyleSheet(theme.QSS)
    return app


def run_chat() -> int:
    app = _app()
    client = DaemonClient()
    win = ChatWindow(client)

    def failed(msg: str) -> None:
        QMessageBox.critical(None, "ARK AI", msg)
        app.quit()

    client.failed.connect(failed)
    app.aboutToQuit.connect(client.close)
    client.start()
    return app.exec()


def run_orb() -> int:
    app = _app()
    app.setQuitOnLastWindowClosed(False)  # la figura vive aunque cierres otras ventanas
    run_dir = paths.ensure_private_dir(paths.runtime_dir())
    lock = QLockFile(str(run_dir / "orb.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        print("La figura de ARK AI ya está abierta.")
        return 0
    client = DaemonClient()
    orb = OrbWindow(client)
    client.failed.connect(lambda msg: (QMessageBox.critical(None, "ARK AI", msg), app.quit()))

    def state(ok: bool, st) -> None:
        if ok and not st["onboarded"]:
            OrbWindow.open_chat()  # primer arranque: el asistente de bienvenida vive en el chat
    client.connected.connect(lambda: client.call("get_state", state))
    app.aboutToQuit.connect(client.close)
    orb.show()
    client.start()
    code = app.exec()
    lock.unlock()
    return code
