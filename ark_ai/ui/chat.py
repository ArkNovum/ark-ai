"""Ventana de chat (modo normal). Usa exactamente el mismo cerebro que la figura flotante."""
from __future__ import annotations

import html
from pathlib import Path

from urllib.parse import parse_qs, quote, urlparse

from PySide6.QtCore import QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QKeyEvent, QPixmap
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
    QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from ark_ai.ui import bubbles, theme
from ark_ai.ui.client import DaemonClient
from ark_ai.ui.confirm import ConfirmManager
from ark_ai.ui.orb import make_icon
from ark_ai.ui.tabs import ensure_unlocked
from ark_ai.ui.wizard import OnboardingDialog, SettingsDialog


class InputBox(QPlainTextEdit):
    submitted = Signal()

    def keyPressEvent(self, e: QKeyEvent) -> None:  # noqa: N802
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submitted.emit()
            return
        super().keyPressEvent(e)


class ChatWindow(QMainWindow):
    def __init__(self, client: DaemonClient):
        super().__init__()
        self.client = client
        self._cid: int | None = None
        self._busy = False
        self._recording = False
        self._streamed = False
        self._name = "Asistente"
        self._started = False
        self._messages: list[dict[str, str]] = []
        self._active_message: int | None = None
        self._all_conversations: list[dict] = []
        self.setWindowTitle("ARK AI")
        self.setWindowIcon(make_icon())
        self.resize(1240, 820)
        self.setMinimumSize(940, 620)
        self.confirm = ConfirmManager(client, self)

        # --- columna izquierda: conversaciones
        left = QWidget()
        left.setObjectName("sidebar")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(18, 22, 18, 18)
        ll.setSpacing(13)
        brand = QHBoxLayout()
        logo = QLabel()
        logo_path = Path(__file__).with_name("assets") / "ark_ai_logo.png"
        if logo_path.is_file():
            logo.setPixmap(QPixmap(str(logo_path)).scaled(56, 44, Qt.AspectRatioMode.KeepAspectRatio,
                                                         Qt.TransformationMode.SmoothTransformation))
        logo.setToolTip("Logo oficial de ARK AI")
        brand.addWidget(logo)
        brand_name = QLabel("ARK AI")
        brand_name.setObjectName("title")
        brand.addWidget(brand_name, 1)
        ll.addLayout(brand)
        workspace_label = QLabel("TU ESPACIO DE TRABAJO")
        workspace_label.setObjectName("eyebrow")
        ll.addWidget(workspace_label)
        new = QPushButton("＋   Nueva conversación")
        new.setObjectName("primary")
        new.clicked.connect(self.new_conversation)
        self.search = QLineEdit()
        self.search.setObjectName("conversationSearch")
        self.search.setPlaceholderText("⌕   Buscar conversación")
        self.search.textChanged.connect(self._filter_conversations)
        self.convs = QListWidget()
        self.convs.itemClicked.connect(self._open_conversation)
        delete = QPushButton("Eliminar conversación")
        delete.setObjectName("quiet")
        delete.clicked.connect(self._delete_conversation)
        ll.addWidget(new)
        ll.addWidget(self.search)
        ll.addWidget(self.convs, 1)
        ll.addWidget(delete)

        # --- columna derecha: mensajes + entrada
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(28, 22, 28, 20)
        rl.setSpacing(16)
        top = QHBoxLayout()
        top.setSpacing(14)
        self.title = QLabel("ARK AI")
        self.title.setObjectName("title")
        self.brain = QLabel("")
        self.brain.setObjectName("muted")
        self.connection = QLabel("●  Conectando")
        self.connection.setObjectName("statusPending")
        settings = QPushButton("Ajustes")
        settings.setObjectName("quiet")
        settings.clicked.connect(self.open_settings)
        top.addWidget(self.title)
        top.addWidget(self.brain, 1)
        top.addWidget(self.connection)
        top.addWidget(settings)
        rl.addLayout(top)
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setObjectName("divider")
        rl.addWidget(divider)
        self.view = bubbles.MessageView()
        self.view.linkClicked.connect(lambda link: self._on_link(QUrl(link)))  # enlaces ark:// de la aplicación
        rl.addWidget(self.view, 1)
        composer = QFrame()
        composer.setObjectName("composer")
        composer_lay = QVBoxLayout(composer)
        composer_lay.setContentsMargins(14, 10, 14, 10)
        composer_lay.setSpacing(8)
        composer_hint = QHBoxLayout()
        input_label = QLabel("MENSAJE")
        input_label.setObjectName("eyebrow")
        composer_hint.addWidget(input_label)
        composer_hint.addStretch(1)
        shortcut = QLabel("Enter para enviar  ·  Shift+Enter para nueva línea")
        shortcut.setObjectName("muted")
        composer_hint.addWidget(shortcut)
        composer_lay.addLayout(composer_hint)
        self.input = InputBox()
        self.input.setObjectName("messageInput")
        self.input.setPlaceholderText("¿En qué te ayudo?")
        self.input.setFixedHeight(66)
        self.input.submitted.connect(self.send)
        composer_lay.addWidget(self.input)
        row = QHBoxLayout()
        self.mic = QPushButton("Hablar")
        self.mic.setObjectName("quiet")
        self.mic.clicked.connect(self.toggle_mic)
        self.stop = QPushButton("Detener respuesta")
        self.stop.setObjectName("quiet")
        self.stop.clicked.connect(lambda: self.client.call("cancel"))
        self.stop.setVisible(False)
        self.send_btn = QPushButton("Enviar")
        self.send_btn.setObjectName("primary")
        self.send_btn.clicked.connect(self.send)
        row.addWidget(self.mic)
        row.addStretch(1)
        row.addWidget(self.stop)
        row.addWidget(self.send_btn)
        composer_lay.addLayout(row)
        rl.addWidget(composer)

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([280, 920])
        self.setCentralWidget(split)
        self.statusBar().showMessage("Conectando con el cerebro…")

        client.event.connect(self._on_event)
        client.connected.connect(self._on_connected)
        client.disconnected.connect(self._on_disconnected)

    # ------------------------------------------------------------------ arranque
    def _on_connected(self) -> None:
        self._set_connection("●  En línea", "statusPill")
        self.client.call("get_state", self._state_loaded)

    def _on_disconnected(self) -> None:
        self._set_connection("●  Reconectando", "statusOffline")
        self.statusBar().showMessage("Se perdió la conexión. Reintentando…")

    def _set_connection(self, text: str, style: str) -> None:
        self.connection.setText(text)
        self.connection.setObjectName(style)
        self.connection.style().unpolish(self.connection)
        self.connection.style().polish(self.connection)

    def _state_loaded(self, ok: bool, st) -> None:
        if not ok:
            self.statusBar().showMessage(str(st))
            return
        if not st["onboarded"]:
            self.hide()
            dlg = OnboardingDialog(self.client, self)
            if dlg.exec() != OnboardingDialog.DialogCode.Accepted:
                self.close()
                return
            self.client.call("get_state", self._state_loaded)
            return
        self.show()
        self._apply_state(st)
        if st["secrets"]["locked"]:
            ensure_unlocked(self.client, self, lambda ok2, m: self.statusBar().showMessage(m) if not ok2 else None)
        if st["interrupted_tasks"] and not self._started:
            QMessageBox.information(
                self, "ARK AI",
                "La última vez ARK AI se cerró mientras trabajaba en algo. Esa tarea NO se repitió sola; "
                "si quieres, vuelve a pedírmela.")
            self.client.call("ack_interrupted")
        self._started = True
        self.refresh_conversations()

    def _apply_state(self, st: dict) -> None:
        self._name = st["assistant_name"] or "Asistente"
        self.title.setText(self._name)
        self.setWindowTitle(f"{self._name} · ARK AI")
        self.brain.setText(f"  {st['provider_label']} · {st['model']}")
        self._set_busy(st["busy"])
        self._show_usage(st["usage"])
        self.mic.setEnabled(True)

    def _show_usage(self, u: dict) -> None:
        limit = f" / {u['limit_session']}" if u["limit_session"] else ""
        self.statusBar().showMessage(f"Tokens de esta sesión: {u['session_total']}{limit}   ·   hoy: {u['today_total']}")

    # ----------------------------------------------------------------- mensajes
    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.send_btn.setEnabled(not busy)
        self.stop.setVisible(busy)

    def _begin(self, who: str, color: str) -> None:
        role = "user" if who == "Tú" else "assistant"
        self._active_message = len(self._messages)
        self._messages.append({"role": role, "content": ""})
        self._render_messages()

    def _text(self, text: str, color: str | None = None, italic: bool = False) -> None:
        if self._active_message is None:
            self._messages.append({"role": "notice", "content": text})
        else:
            self._messages[self._active_message]["content"] += text
        self._render_messages()

    def _render_messages(self) -> None:
        bar = self.view.verticalScrollBar()
        follow = bar.value() >= bar.maximum() - 4
        items = []
        for message in self._messages:
            role, content = message["role"], message["content"]
            if role == "user" and message.get("source") == "voice":
                continue
            if role == "file":
                items.append(bubbles.file_item(content))
            elif role == "user":
                items.append(bubbles.message_item("user", "TÚ", content))
            elif role == "assistant":
                items.append(bubbles.message_item("assistant", self._name.upper(), content))
            else:
                items.append(bubbles.message_item("notice", "", content))
        if not items:
            items.append(bubbles.welcome_item(self._welcome_html()))
        self.view.set_items(items)
        if follow:
            QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))

    SUGGESTIONS = (
        ("📄", "Crea un documento Word con un resumen de mis ideas", "Crea un documento Word con "),
        ("📊", "Haz una presentación de PowerPoint sobre…", "Haz una presentación de PowerPoint sobre "),
        ("🎨", "Dibuja una ilustración (logo, ícono, escena)", "Dibuja una ilustración de "),
        ("📈", "Prepara una hoja de Excel con una tabla", "Prepara una hoja de Excel con "),
    )

    def _welcome_html(self) -> str:
        links = "".join(
            f'<p style="margin:7px 0"><a href="ark://prompt?t={quote(seed)}" style="color:#e6bd68;text-decoration:none">'
            f'{icon}&nbsp; {html.escape(label)}</a></p>' for icon, label, seed in self.SUGGESTIONS)
        return ('<p style="color:#edf0f5;font-size:15pt;margin-top:34px"><b>¿Qué hacemos hoy?</b></p>'
                '<p style="color:#888e9a;font-size:11pt">Pídeme lo que necesites o empieza con una idea. '
                'Tus chats anteriores están en el panel izquierdo.</p>' + links)

    def _on_link(self, url: QUrl) -> None:
        parsed = urlparse(url.toString())
        if parsed.scheme != "ark":
            return  # nunca se abren enlaces externos desde el chat
        q = parse_qs(parsed.query)
        value = (q.get("p") or q.get("t") or [""])[0]
        if parsed.netloc == "prompt":
            self.input.setPlainText(value)
            self.input.setFocus()
            cursor = self.input.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            self.input.setTextCursor(cursor)
            return
        target = Path(value)
        if not target.exists():
            self.statusBar().showMessage("Ese archivo ya no existe en esa ubicación.", 6000)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target if parsed.netloc == "open" else target.parent)))

    def send(self) -> None:
        text = self.input.toPlainText().strip()
        if not text or self._busy:
            return
        self.input.clear()
        self._active_message = None
        self._messages.append({"role": "user", "content": text})
        self._render_messages()
        self._set_busy(True)
        extra = {"conversation_id": self._cid} if self._cid else {}

        def sent(ok: bool, d) -> None:
            if ok:
                self._cid = d["conversation_id"]
            else:
                self._set_busy(False)
                self._text(f"\n{d}\n", "#ff7b7b")
        self.client.call("chat", sent, text=text, **extra)

    def _on_event(self, name: str, d: dict) -> None:
        if name == "turn_start":
            self._set_busy(True)
            self._streamed = False
            self._active_message = None
            self._begin(self._name, theme.ACCENT)
        elif name == "token":
            self._streamed = True
            self._text(d["text"])
        elif name == "tool_start":
            self._text(f"\n🔧 {d['summary']}\n", "#8a93a6", italic=True)
        elif name == "tool_end" and not d.get("ok"):
            self._text(f"   ↳ {d.get('note', '')}\n", "#d9a05b", italic=True)
        elif name == "file_created":
            self._messages.append({"role": "file", "content": d["path"]})
            self._render_messages()
        elif name == "message_done":
            if not self._streamed:
                self._text(d["text"])
            self._active_message = None
            self._set_busy(False)
            self.refresh_conversations()
        elif name == "turn_error":
            self._text(f"\n{d['message']}\n", "#ff7b7b")
            self._active_message = None
            self._set_busy(False)
        elif name == "turn_cancelled":
            self._text("\n[cancelado]\n", "#8a93a6", italic=True)
            self._active_message = None
            self._set_busy(False)
        elif name == "usage":
            self._show_usage(d)
        elif name == "notice":
            self.statusBar().showMessage(d["message"], 8000)
        elif name == "data_reset":
            self._messages.clear()
            self._active_message = None
            self._render_messages()
            self._cid = None
            self.client.call("get_state", self._state_loaded)

    # ------------------------------------------------------------ conversaciones
    def refresh_conversations(self) -> None:
        def got(ok: bool, data) -> None:
            self._all_conversations = data if ok else []
            self._filter_conversations(self.search.text())
        self.client.call("list_conversations", got)

    def _filter_conversations(self, query: str) -> None:
        self.convs.clear()
        normalized = query.casefold().strip()
        for c in self._all_conversations:
            if normalized and normalized not in (c["title"] or "").casefold():
                continue
            it = QListWidgetItem(c["title"] or "(sin título)")
            it.setData(Qt.ItemDataRole.UserRole, c["id"])
            self.convs.addItem(it)
            if c["id"] == self._cid:
                self.convs.setCurrentItem(it)

    def new_conversation(self) -> None:
        self._cid = None
        self.convs.clearSelection()
        self._messages.clear()
        self._active_message = None
        self._render_messages()
        self.input.setFocus()

    def _open_conversation(self, item: QListWidgetItem) -> None:
        cid = item.data(Qt.ItemDataRole.UserRole)

        def got(ok: bool, msgs) -> None:
            if not ok:
                return
            self._cid = cid
            self._messages.clear()
            self._active_message = None
            for m in msgs:
                self._messages.append({"role": m["role"], "content": m["content"], "source": m.get("source", "chat")})
            self._render_messages()
        self.client.call("get_conversation", got, conversation_id=cid)

    def _delete_conversation(self) -> None:
        it = self.convs.currentItem()
        if it is None:
            return
        if QMessageBox.question(self, "ARK AI", "¿Borrar esta conversación?") != QMessageBox.StandardButton.Yes:
            return
        cid = it.data(Qt.ItemDataRole.UserRole)

        def deleted(ok: bool, d) -> None:
            if cid == self._cid:
                self.new_conversation()
            self.refresh_conversations()
        self.client.call("delete_conversation", deleted, conversation_id=cid)

    # ------------------------------------------------------------------- varios
    def toggle_mic(self) -> None:
        if not self._recording:
            def started(ok: bool, d) -> None:
                if ok:
                    self._recording = True
                    self.mic.setText("⏺ Escuchando… (clic para terminar)")
                else:
                    QMessageBox.information(self, "Micrófono", str(d))
            self.client.call("stt_start", started)
            return
        self._recording = False
        self.mic.setText("🎤 Hablar")
        self.statusBar().showMessage("Transcribiendo…")

        def stopped(ok: bool, d) -> None:
            self.statusBar().clearMessage()
            if not ok:
                QMessageBox.information(self, "Micrófono", str(d))
            elif d["text"]:
                recognized = d["text"].strip()
                if not recognized:
                    return
                self.statusBar().showMessage("Enviando transcripción al asistente…")
                extra = {"conversation_id": self._cid} if self._cid else {}
                def sent(ok2: bool, result) -> None:
                    if ok2:
                        self._cid = result["conversation_id"]
                    else:
                        QMessageBox.information(self, "Micrófono", str(result))
                    self.statusBar().clearMessage()
                self.client.call("chat", sent, text=recognized, source="voice", **extra)
        self.client.call("stt_stop", stopped)

    def open_settings(self) -> None:
        SettingsDialog(self.client, self).exec()
        self.client.call("get_state", lambda ok, st: self._apply_state(st) if ok else None)
