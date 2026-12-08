"""Burbujas de chat redondeadas (widgets reales, no HTML).

El HTML de Qt no soporta bordes redondeados, por eso cada mensaje es un QFrame con `border-radius`
(el estilo vive en theme.QSS). La lista solo reconstruye lo que cambia, así que el texto que llega
en streaming no parpadea ni obliga a redibujar todo el historial.
"""
from __future__ import annotations

import html
import re
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

TEXT = "#edf0f5"
MUTED = "#969daa"
GOLD = "#e6bd68"
GREEN = "#83d6a0"

BUBBLE_FRACTION = 0.74       # ancho máximo de una burbuja respecto al área visible
MIN_BUBBLE_WIDTH = 240
H_PADDING = 17               # relleno horizontal interno de la burbuja

FRAME_NAMES = {
    "user": "bubbleUser",
    "assistant": "bubbleAssistant",
    "notice": "bubbleNotice",
    "file": "fileCard",
    "welcome": "welcomeBox",
}

_FENCE = re.compile(r"```[\w+#.-]*[ \t]*\n?(.*?)(?:```|$)", re.S)
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_CODE_SPAN = ('<span style="font-family:monospace;background-color:#0c0d11;color:#f0d28d">'
              "&nbsp;{}&nbsp;</span>")
_CODE_BLOCK = ('<pre style="margin:8px 0;background-color:#0c0d11;color:#d9dde6;'
               'font-family:monospace;font-size:10pt">{}</pre>')
_PARAGRAPH = '<p style="margin:0;line-height:150%">{}</p>'
TYPING_HTML = f'<p style="margin:0;color:{MUTED};letter-spacing:4px">●●●</p>'


def _escape(text: str) -> str:
    return html.escape(text, quote=False)


def _inline(escaped: str) -> str:
    """Código en línea y negritas sobre texto que YA está escapado."""
    out: list[str] = []
    pos = 0
    for m in _INLINE_CODE.finditer(escaped):
        out.append(_BOLD.sub(r"<b>\1</b>", escaped[pos:m.start()]))
        out.append(_CODE_SPAN.format(m.group(1)))
        pos = m.end()
    out.append(_BOLD.sub(r"<b>\1</b>", escaped[pos:]))
    return "".join(out).replace("\n", "<br>")


def format_text(text: str) -> str:
    """Convierte el texto del mensaje en HTML seguro (todo se escapa; solo se añaden etiquetas propias)."""
    if not text.strip():
        return TYPING_HTML
    parts: list[str] = []
    pos = 0
    for m in _FENCE.finditer(text):
        before = text[pos:m.start()].strip("\n")
        if before:
            parts.append(_PARAGRAPH.format(_inline(_escape(before))))
        parts.append(_CODE_BLOCK.format(_escape(m.group(1).rstrip("\n"))))
        pos = m.end()
    rest = text[pos:].strip("\n")
    if rest:
        parts.append(_PARAGRAPH.format(_inline(_escape(rest))))
    return "".join(parts) or TYPING_HTML


# ------------------------------------------------------------------ elementos de la lista
def message_item(role: str, author: str, content: str) -> dict:
    kind = role if role in ("user", "assistant") else "notice"
    return {"kind": kind, "author": author, "html": format_text(content), "key": (kind, author)}


def file_item(path: str) -> dict:
    p = Path(path)
    body = (
        f'<p style="margin:0;color:{GREEN};font-size:9pt;font-weight:bold;letter-spacing:1px">ARCHIVO GUARDADO</p>'
        f'<p style="margin:5px 0 0 0;color:{TEXT};font-size:11pt"><b>{_escape(p.name)}</b></p>'
        f'<p style="margin:2px 0 0 0;color:{MUTED}">en {_escape(str(p.parent))}</p>'
        f'<p style="margin:9px 0 0 0"><a href="ark://open?p={quote(path)}" style="color:{GOLD};text-decoration:none">'
        f'Abrir archivo</a>&nbsp;&nbsp;·&nbsp;&nbsp;'
        f'<a href="ark://folder?p={quote(path)}" style="color:{GOLD};text-decoration:none">Mostrar carpeta</a></p>'
    )
    return {"kind": "file", "author": "", "html": body, "key": ("file", path)}


def welcome_item(body_html: str) -> dict:
    return {"kind": "welcome", "author": "", "html": body_html, "key": ("welcome", "")}


# ------------------------------------------------------------------ widgets
class _Row(QWidget):
    def __init__(self, item: dict, on_link) -> None:
        super().__init__()
        kind = item["kind"]
        self._kind = kind
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(5)

        self.label = QLabel()
        self.label.setObjectName("bubbleText")
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setWordWrap(True)
        self.label.setOpenExternalLinks(False)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                           | Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.label.linkActivated.connect(on_link)

        frame = QFrame()
        frame.setObjectName(FRAME_NAMES[kind])
        inner = QVBoxLayout(frame)
        pad_x = 0 if kind == "welcome" else H_PADDING
        pad_y = 0 if kind == "welcome" else 12
        inner.setContentsMargins(pad_x, pad_y - 1 if pad_y else 0, pad_x, pad_y)
        inner.addWidget(self.label)

        author = item.get("author") or ""
        if author and kind in ("user", "assistant"):
            tag = QLabel(author)
            tag.setObjectName("bubbleAuthor")
            col.addWidget(tag)
            col.setAlignment(tag, Qt.AlignmentFlag.AlignRight if kind == "user" else Qt.AlignmentFlag.AlignLeft)
        col.addWidget(frame)

        if kind == "user":
            outer.addStretch(1)
            outer.addLayout(col)
        elif kind == "notice":
            outer.addStretch(1)
            outer.addLayout(col)
            outer.addStretch(1)
        else:
            outer.addLayout(col)
            outer.addStretch(1)
        self.set_html(item["html"])

    def set_html(self, body: str) -> None:
        self.label.setText(body)

    def set_max_width(self, width: int) -> None:
        pad = 0 if self._kind == "welcome" else H_PADDING * 2
        self.label.setMaximumWidth(max(120, width - pad))


class MessageView(QScrollArea):
    """Lista desplazable de burbujas. Emite `linkClicked` con los enlaces ark:// de las tarjetas."""

    linkClicked = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("conversationView")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._body = QWidget()
        self._body.setObjectName("conversationBody")
        self._column = QVBoxLayout(self._body)
        self._column.setContentsMargins(8, 12, 12, 16)
        self._column.setSpacing(16)
        self._column.addStretch(1)
        self.setWidget(self._body)
        self._rows: list[_Row] = []
        self._items: list[dict] = []

    # ---------------------------------------------------------------- API
    def set_items(self, items: list[dict]) -> None:
        keep = 0
        for old, new in zip(self._items, items):
            if old["key"] != new["key"]:
                break
            keep += 1
        while len(self._rows) > keep:
            row = self._rows.pop()
            self._column.removeWidget(row)
            row.hide()
            row.deleteLater()
        for i in range(keep):
            if self._items[i]["html"] != items[i]["html"]:
                self._rows[i].set_html(items[i]["html"])
        width = self._bubble_width()
        for item in items[keep:]:
            row = _Row(item, lambda link: self.linkClicked.emit(link))
            row.set_max_width(width)
            self._column.insertWidget(self._column.count() - 1, row)
            self._rows.append(row)
        self._items = list(items)

    # ---------------------------------------------------------------- tamaño
    def _bubble_width(self) -> int:
        return max(MIN_BUBBLE_WIDTH, int(self.viewport().width() * BUBBLE_FRACTION))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        width = self._bubble_width()
        for row in self._rows:
            row.set_max_width(width)
