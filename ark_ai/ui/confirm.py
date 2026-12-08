"""Ventanas de confirmación: el asistente pide permiso antes de actuar.

Para archivos nuevos el usuario ve EXACTAMENTE dónde se guardarán (carpeta y nombre), puede cambiar la
ubicación con «Cambiar ubicación…», y para ilustraciones ve una VISTA PREVIA antes de aceptar.
"""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import QByteArray, QObject, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from ark_ai.ui.client import DaemonClient

LEVEL_TEXT = {
    "write": "Esta acción crea o modifica archivos.",
    "system": "Esta acción actúa sobre tu equipo.",
    "read": "Esta acción lee contenido de tu equipo.",
}
KIND_ICON = {"docx": "📄", "odt": "📄", "pdf": "📕", "pptx": "📊", "xlsx": "📈", "csv": "📈", "svg": "🎨", "png": "🖼",
             "jpg": "🖼", "jpeg": "🖼", "wav": "🔊", "md": "📝", "txt": "📝"}


def render_svg_preview(svg: str, size: int = 340) -> QPixmap | None:
    """Dibuja el SVG (ya validado por el cerebro) para que el usuario compruebe que es lo que pidió."""
    try:
        from PySide6.QtSvg import QSvgRenderer
    except ImportError:
        return None
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    if not renderer.isValid():
        return None
    ratio = renderer.defaultSize()
    w, h = (ratio.width() or size), (ratio.height() or size)
    scale = size / max(w, h)
    img = QImage(max(int(w * scale), 1), max(int(h * scale), 1), QImage.Format.Format_ARGB32)
    img.fill(QColor("#ffffff"))
    painter = QPainter(img)
    renderer.render(painter)
    painter.end()
    return QPixmap.fromImage(img)


class ConfirmDialog(QDialog):
    def __init__(self, data: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self.data = data
        self.chosen_path: str | None = None
        info = data.get("info") or {}
        self.setWindowTitle("ARK AI pide permiso")
        self.setModal(False)
        self.setMinimumWidth(520)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        title = QLabel(f"<b>{html.escape(data.get('summary', ''))}</b>")
        title.setWordWrap(True)
        title.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(title)
        what = LEVEL_TEXT.get(data.get("level", ""), "")
        if what:
            note = QLabel(what)
            note.setObjectName("muted")
            lay.addWidget(note)

        # --- destino exacto
        self.dest_label = QLabel()
        self.dest_label.setTextFormat(Qt.TextFormat.RichText)
        self.dest_label.setWordWrap(True)
        self.dest_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if info.get("path"):
            card = QFrame()
            card.setObjectName("composer")
            cl = QVBoxLayout(card)
            eyebrow = QLabel("SE GUARDARÁ EN")
            eyebrow.setObjectName("eyebrow")
            eyebrow.setStyleSheet("background:transparent")
            cl.addWidget(eyebrow)
            self.dest_label.setStyleSheet("background:transparent")
            cl.addWidget(self.dest_label)
            if info.get("can_change_path"):
                row = QHBoxLayout()
                change = QPushButton("Cambiar ubicación…")
                change.clicked.connect(self._change_path)
                row.addWidget(change)
                row.addStretch(1)
                cl.addLayout(row)
            lay.addWidget(card)
            self._show_dest(info["path"])

        # --- vista previa de la ilustración
        prev = info.get("preview") or {}
        if prev.get("kind") == "svg":
            pix = render_svg_preview(prev.get("data", ""))
            if pix is not None:
                pic = QLabel()
                pic.setPixmap(pix)
                pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
                hint = QLabel("Vista previa. Si no es lo que pediste, pulsa Denegar y dime qué cambiar.")
                hint.setObjectName("muted")
                hint.setWordWrap(True)
                lay.addWidget(pic)
                lay.addWidget(hint)

        if data.get("warning"):
            warn = QLabel("⚠  " + html.escape(data["warning"]).replace("\n", "<br>⚠  "))
            warn.setTextFormat(Qt.TextFormat.RichText)
            warn.setWordWrap(True)
            warn.setStyleSheet("background:#2d2119;color:#e4b67b;border:1px solid #57412a;border-radius:9px;padding:9px;")
            lay.addWidget(warn)

        if data.get("details"):
            toggle = QPushButton("Ver detalles")
            toggle.setObjectName("quiet")
            box = QPlainTextEdit(data["details"])
            box.setReadOnly(True)
            box.setMaximumHeight(160)
            box.setVisible(False)
            toggle.clicked.connect(lambda: (box.setVisible(not box.isVisible()),
                                            toggle.setText("Ocultar detalles" if box.isVisible() else "Ver detalles")))
            lay.addWidget(toggle)
            lay.addWidget(box)

        row = QHBoxLayout()
        row.addStretch(1)
        self.deny = QPushButton("Denegar")
        self.allow = QPushButton("Permitir")
        self.allow.setObjectName("primary")
        self.deny.setDefault(True)
        self.allow.clicked.connect(self.accept)
        self.deny.clicked.connect(self.reject)
        row.addWidget(self.deny)
        row.addWidget(self.allow)
        lay.addLayout(row)

    def _show_dest(self, path: str) -> None:
        p = Path(path)
        icon = KIND_ICON.get(p.suffix.lower().lstrip("."), "📄")
        self.dest_label.setText(f"{icon}  <b>{html.escape(p.name)}</b><br>"
                                f"<span style='color:#969daa'>en</span> {html.escape(str(p.parent))}")

    def _change_path(self) -> None:
        start = self.chosen_path or (self.data.get("info") or {}).get("path", "")
        path, _ = QFileDialog.getSaveFileName(self, "Guardar como", start)
        if path:
            self.chosen_path = path
            self._show_dest(path)


class ConfirmManager(QObject):
    """Muestra las peticiones de permiso. La primera respuesta gana; las demás ventanas se cierran."""

    def __init__(self, client: DaemonClient, parent_widget: QWidget | None = None):
        super().__init__(parent_widget)
        self._client = client
        self._parent = parent_widget
        self._open: dict[str, ConfirmDialog] = {}
        client.event.connect(self._on_event)

    def _on_event(self, name: str, data: dict) -> None:
        if name == "confirm_request":
            self._show(data)
        elif name == "confirm_resolved":
            box = self._open.pop(data.get("id", ""), None)
            if box is not None:
                box.setProperty("auto_closed", True)
                box.close()

    def _show(self, d: dict) -> None:
        rid = d["id"]
        box = ConfirmDialog(d, self._parent)

        def finished(code: int) -> None:
            self._open.pop(rid, None)
            if box.property("auto_closed"):
                return  # otra ventana ya respondió
            allowed = code == QDialog.DialogCode.Accepted
            extra = {"path": box.chosen_path} if allowed and box.chosen_path else {}
            self._client.call("confirm_response", None, request_id=rid, allow=allowed, **extra)

        box.finished.connect(finished)
        self._open[rid] = box
        box.open()
