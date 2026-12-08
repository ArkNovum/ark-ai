"""Asistente de bienvenida (primer arranque) y ventana de Ajustes."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QMessageBox, QPushButton, QScrollArea,
    QStackedWidget, QVBoxLayout, QWidget,
)

from ark_ai.ui.client import DaemonClient
from ark_ai.ui.tabs import (
    BrainTab, MediaTab, MemoryTab, PermissionsTab, PersonalityTab, SystemTab, UsageTab, label, run_chain,
)


class WelcomePage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.addWidget(label("Bienvenido a ARK AI", "title"))
        lay.addWidget(label(
            "ARK AI es un asistente personal que vive en tu equipo. En unos pasos vas a:\n\n"
            "   1. Ponerle nombre a tu asistente y decidir cómo te llama y cómo se comporta.\n"
            "   2. Elegir su cerebro: un modelo local con Ollama o un servicio en la nube con tu propia clave.\n"
            "   3. Decidir qué carpetas puede usar y si arranca con tu PC.\n\n"
            "Tu clave de API es tuya: ARK AI no tiene servidores propios ni te cobra nada. Lo único que sale de tu "
            "equipo es lo que le escribes al proveedor de IA que tú elijas.\n\n"
            "Todo se puede cambiar después en Ajustes."))
        lay.addStretch(1)

    def load(self) -> None:
        pass

    def save(self, done) -> None:
        done(True, "")


class FinishPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.addWidget(label("¡Todo listo!", "title"))
        lay.addWidget(label(
            "Al terminar se abrirá el chat. Cuando quieras, abre el modo asistente (la figura flotante) con:\n\n"
            "      ark-ai orb\n\n"
            "Haz clic en la figura para hablarle con el micrófono (si lo activaste), arrástrala para moverla y "
            "usa el clic derecho para ver sus opciones. Cerrar el chat no apaga al asistente."))
        lay.addStretch(1)

    def load(self) -> None:
        pass

    def save(self, done) -> None:
        done(True, "")


class OnboardingDialog(QDialog):
    def __init__(self, client: DaemonClient, parent: QWidget | None = None):
        super().__init__(parent)
        self.client = client
        self.setWindowTitle("ARK AI · Configuración inicial")
        self.resize(800, 740)
        self.setModal(True)
        self.pages: list[QWidget] = [WelcomePage(), PersonalityTab(client, with_history=False),
                                     BrainTab(client), PermissionsTab(client, onboarding=True),
                                     MediaTab(client), UsageTab(client), FinishPage()]
        self.stack = QStackedWidget()
        for p in self.pages:
            p.setContentsMargins(18, 16, 18, 18)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(p)
            self.stack.addWidget(scroll)
        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        self.progress = QLabel("")
        self.progress.setObjectName("muted")
        self.back = QPushButton("Atrás")
        self.next = QPushButton("Siguiente")
        self.next.setObjectName("primary")
        self.back.clicked.connect(self._back)
        self.next.clicked.connect(self._next)
        row = QHBoxLayout()
        row.addWidget(self.progress)
        row.addStretch(1)
        row.addWidget(self.back)
        row.addWidget(self.next)
        lay = QVBoxLayout(self)
        lay.addWidget(self.stack, 1)
        lay.addWidget(self.error)
        lay.addLayout(row)
        self._index = 0
        self._show(0)
        for p in self.pages:
            p.load()

    def _show(self, i: int) -> None:
        self._index = i
        self.stack.setCurrentIndex(i)
        self.progress.setText(f"Paso {i + 1} de {len(self.pages)}")
        self.back.setEnabled(i > 0)
        self.next.setText("Finalizar" if i == len(self.pages) - 1 else "Siguiente")
        self.error.setText("")

    def _back(self) -> None:
        if self._index > 0:
            self._show(self._index - 1)

    def _next(self) -> None:
        self.next.setEnabled(False)
        page = self.pages[self._index]
        self._attempt = getattr(self, "_attempt", 0) + 1
        attempt = self._attempt
        answered = {"v": False}

        def watchdog() -> None:  # el cerebro no contestó: no dejamos el botón bloqueado para siempre
            if answered["v"] or attempt != self._attempt:
                return
            self.next.setEnabled(True)
            self.error.setText("El cerebro de ARK AI no respondió. Cierra esta ventana, ejecuta "
                               "'ark-ai stop' en una terminal y vuelve a abrir ARK AI.")

        QTimer.singleShot(20_000, watchdog)

        def saved(ok: bool, msg: str) -> None:
            answered["v"] = True
            if not ok:
                self.next.setEnabled(True)
                self.error.setText(msg)
                return
            if self._index == len(self.pages) - 1:
                self.client.call("complete_onboarding", self._finished)
            else:
                self.next.setEnabled(True)
                self._show(self._index + 1)
        page.save(saved)

    def _finished(self, ok: bool, data) -> None:
        self.next.setEnabled(True)
        if ok:
            self.accept()
        else:
            self.error.setText(str(data))

    def reject(self) -> None:  # noqa: D401 - cerrar sin terminar
        if QMessageBox.question(self, "ARK AI", "Aún no terminaste la configuración. ¿Salir de todos modos?") \
                == QMessageBox.StandardButton.Yes:
            super().reject()


class SettingsDialog(QDialog):
    def __init__(self, client: DaemonClient, parent: QWidget | None = None):
        super().__init__(parent)
        self.client = client
        self.setWindowTitle("ARK AI · Ajustes")
        self.resize(1080, 780)
        self.setMinimumSize(900, 650)
        self.sections: list[tuple[str, QWidget]] = [
            ("Personalidad", PersonalityTab(client)), ("Cerebro", BrainTab(client)),
            ("Permisos", PermissionsTab(client)), ("Multimedia", MediaTab(client)),
            ("Uso", UsageTab(client)), ("Memoria", MemoryTab(client)), ("Sistema", SystemTab(client)),
        ]
        self.nav = QListWidget()
        self.nav.setObjectName("settingsNav")
        self.nav.setFixedWidth(205)
        self.pages = QStackedWidget()
        for name, w in self.sections:
            self.nav.addItem(name)
            w.setContentsMargins(18, 16, 18, 18)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(w)
            self.pages.addWidget(scroll)
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.setCurrentRow(0)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setObjectName("muted")
        save = QPushButton("Guardar cambios")
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.accept)
        heading = QLabel("Preferencias")
        heading.setObjectName("title")
        subheading = QLabel("Personaliza ARK AI para tu equipo")
        subheading.setObjectName("muted")
        header = QVBoxLayout()
        header.setSpacing(3)
        header.addWidget(heading)
        header.addWidget(subheading)
        nav_panel = QVBoxLayout()
        nav_panel.setContentsMargins(0, 0, 0, 0)
        nav_title = QLabel("CONFIGURACIÓN")
        nav_title.setObjectName("eyebrow")
        nav_panel.addWidget(nav_title)
        nav_panel.addWidget(self.nav, 1)
        content = QHBoxLayout()
        content.setSpacing(18)
        content.addLayout(nav_panel)
        content.addWidget(self.pages, 1)
        footer = QHBoxLayout()
        footer.addWidget(self.status, 1)
        footer.addWidget(save)
        footer.addWidget(close)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 18)
        lay.setSpacing(18)
        lay.addLayout(header)
        lay.addLayout(content, 1)
        lay.addLayout(footer)
        for _, w in self.sections:
            w.load()

    def _save(self) -> None:
        steps = [w.save for _, w in self.sections]

        def finish(ok: bool, msg: str) -> None:
            self.status.setObjectName("ok" if ok else "error")
            self.status.setStyleSheet("")
            self.status.setText("Guardado ✔  (se aplica desde el siguiente mensaje)" if ok else msg)
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)
        run_chain(steps, finish)
