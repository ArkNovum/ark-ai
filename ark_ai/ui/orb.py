"""Modo asistente: el orbe flotante y persistente (esfera de energía, sin logo).

- Reposo: respira suave; dentro gira un icosaedro tenue.
- Pensando: pulsa y el núcleo gira más rápido.
- Hablando: la esfera se deforma y "late" con el volumen real de la voz, salen ondas y un
  ecualizador circular. Si no hay volumen real (respuesta solo en texto) simula el habla.
- Escuchando: se pone roja y el ecualizador reacciona mientras graba tu voz.
Clic = empezar/terminar de grabar tu voz. Arrastrar = mover. Clic derecho = menú.
"""
from __future__ import annotations

import math
import random
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRectF, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QWidget

from ark_ai.ui import geometry
from ark_ai.ui.client import DaemonClient
from ark_ai.ui.confirm import ConfirmManager

COLORS = {
    "Cian": QColor(80, 210, 255),
    "Violeta": QColor(170, 120, 255),
    "Verde": QColor(90, 255, 170),
    "Ámbar": QColor(230, 189, 104),
    "Plata": QColor(205, 210, 220),
}
LISTEN_COLOR = QColor(255, 90, 90)


def make_icon() -> QIcon:
    """Logo oficial de ARK AI, con un fallback vectorial si falta el recurso."""
    logo = Path(__file__).with_name("assets") / "ark_ai_logo.png"
    if logo.is_file():
        source = QPixmap(str(logo))
        if not source.isNull():
            pm = QPixmap(64, 64)
            pm.fill(QColor("#050608"))
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            scaled = source.scaled(62, 62, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap((64 - scaled.width()) // 2, (64 - scaled.height()) // 2, scaled)
            p.end()
            return QIcon(pm)
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pts = geometry.project(0.6, 22, 64)
    p.setPen(QPen(COLORS["Cian"], 1.6))
    for i, j in geometry.EDGES:
        p.drawLine(QPointF(pts[i][0], pts[i][1]), QPointF(pts[j][0], pts[j][1]))
    p.end()
    return QIcon(pm)


# ------------------------------------------------------------------ subtítulos
class Caption(QWidget):
    """Burbuja con el texto de la respuesta, junto a la figura (por si no hay voz)."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.label = QLabel(self)
        self.label.setWordWrap(True)
        self.label.setFixedWidth(340)
        self.label.setStyleSheet("background-color: rgba(16,17,22,238); color:#edf0f5; border:1px solid #e6bd68;"
                                 "border-radius:10px; padding:10px; font-size:13px;")
        self._hide = QTimer(self)
        self._hide.setSingleShot(True)
        self._hide.timeout.connect(self.hide)
        self._text = ""

    def show_text(self, text: str, hide_after_ms: int = 0) -> None:
        self._text = text
        tail = text if len(text) <= 420 else "…" + text[-420:]
        self.label.setText(tail)
        self.label.adjustSize()
        self.resize(self.label.size())
        self.show()
        if hide_after_ms:
            self._hide.start(hide_after_ms)
        else:
            self._hide.stop()

    def append(self, chunk: str) -> None:
        self.show_text(self._text + chunk)


# ------------------------------------------------------------------- la figura
class OrbWindow(QWidget):
    SIZE = 300

    def __init__(self, client: DaemonClient):
        super().__init__()
        self.client = client
        self.setWindowTitle("ARK AI")
        self.setWindowIcon(make_icon())
        self.setFixedSize(self.SIZE, self.SIZE)
        # En Wayland "siempre encima" depende del compositor (en KDE se puede forzar con una regla de ventana).
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.color = COLORS["Ámbar"]
        self.mode = "idle"  # idle | thinking | speaking | listening
        self._level = 0.0
        self._glow = 0.0
        self._angle = 0.0
        self._t0 = time.monotonic()
        self._last = self._t0
        self._press: QPoint | None = None
        self._dragging = False
        self._manual_last: QPoint | None = None
        self._manual = False
        self._recording = False
        self._cid: int | None = None
        self._voice = 0.0            # volumen suavizado (0..1) que deforma la esfera
        self._level_at = 0.0         # cuándo llegó el último volumen real
        self._ripples: list[float] = []
        self._next_ripple = 0.0
        self._tts_enabled = True
        self.caption = Caption()
        self.confirm = ConfirmManager(client, None)

        self._restore_position()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(33)  # ~30 fps: fluido y casi sin gasto de CPU
        client.event.connect(self._on_event)
        client.connected.connect(self._refresh_name)

    # ---------------------------------------------------------- estado/eventos
    def _refresh_name(self) -> None:
        def got(ok, d) -> None:
            if ok:
                self.setToolTip(d.get("assistant_name", "ARK AI"))
                self._tts_enabled = bool(d.get("tts_enabled", True))
        self.client.call("get_state", got)

    def _on_event(self, name: str, d: dict) -> None:
        if name == "orb_mode":
            self.mode = d.get("mode", "idle")
            if self.mode == "idle":
                self._level = 0.0
        elif name == "level":
            self._level = float(d.get("value", 0.0))
            self._level_at = time.monotonic()
        elif name == "turn_start":
            self.caption.show_text("…")
        elif name == "token":
            if self.caption._text == "…":
                self.caption.show_text(d.get("text", ""))
            else:
                self.caption.append(d.get("text", ""))
        elif name == "message_done":
            self.caption.show_text(d.get("text", ""), 9000)
        elif name in ("turn_error", "notice"):
            self.caption.show_text(d.get("message", ""), 9000)
        elif name == "data_reset":
            self.caption.show_text("Los datos se restablecieron. Abre el chat para configurar de nuevo.", 9000)

    @staticmethod
    def _fake_speech(t: float) -> float:
        """Envolvente que imita sílabas: se usa cuando no llega el volumen real de la voz."""
        return max(0.0, min(1.0, 0.12 + 0.55 * abs(math.sin(t * 8.3)) * (0.65 + 0.35 * math.sin(t * 2.1))
                            + 0.25 * abs(math.sin(t * 13.7 + 1.3))))

    def _current_level(self, now: float, t: float) -> float:
        if self.mode == "speaking":
            if now - self._level_at < 0.35:
                return max(0.0, min(1.0, self._level))
            return self._fake_speech(t)
        if self.mode == "listening":
            return 0.30 + 0.12 * abs(math.sin(t * 7.0)) + 0.1 * math.sin(t * 3.1)
        return 0.0

    def _target(self, t: float, level: float) -> float:
        if self.mode == "speaking":
            return max(0.2, min(1.0, 0.25 + 0.75 * level))
        if self.mode == "listening":
            return 0.35 + 0.1 * math.sin(t * 5)
        if self.mode == "thinking":
            return 0.22 + 0.10 * math.sin(t * 3)
        return 0.06 + 0.04 * math.sin(t * 1.5)

    def _tick(self) -> None:
        now = time.monotonic()
        dt, self._last = now - self._last, now
        t = now - self._t0
        level = self._current_level(now, t)
        self._voice += (level - self._voice) * (0.5 if level > self._voice else 0.2)
        target = self._target(t, level)
        self._glow += (target - self._glow) * (0.35 if target > self._glow else 0.10)
        boost = 1.6 if self.mode == "thinking" else 1.0
        self._angle += dt * (0.35 + 1.4 * self._glow) * boost
        # ondas que salen de la esfera mientras habla
        if self.mode == "speaking" and self._voice > 0.25 and now >= self._next_ripple:
            self._ripples.append(now)
            self._next_ripple = now + 0.46 - 0.22 * self._voice
        self._ripples = [b for b in self._ripples if now - b < 1.3]
        self.update()

    # ------------------------------------------------------------------ dibujo
    def _body_path(self, c: float, radius: float, t: float, v: float) -> QPainterPath:
        """Contorno de la esfera: casi redondo en reposo; al hablar se deforma con el volumen."""
        n = 72
        pts = []
        for i in range(n):
            th = 2 * math.pi * i / n
            wob = 0.8 * math.sin(2 * th + t * 1.3)
            wob += v * (6.0 * math.sin(3 * th + t * 7.0) + 4.0 * math.sin(5 * th - t * 9.5)
                        + 2.2 * math.sin(7 * th + t * 13.0))
            r = radius + wob
            pts.append(QPointF(c + r * math.cos(th), c + r * math.sin(th)))
        path = QPainterPath()
        mid = lambda a, b: QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)  # noqa: E731
        path.moveTo(mid(pts[-1], pts[0]))
        for i in range(n):
            path.quadTo(pts[i], mid(pts[i], pts[(i + 1) % n]))
        path.closeSubpath()
        return path

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        now = time.monotonic()
        t = now - self._t0
        g, v, c = self._glow, self._voice, self.SIZE / 2
        base = LISTEN_COLOR if self.mode == "listening" else self.color
        radius = 72 * (1 + 0.025 * math.sin(t * 1.7)) + 10 * v

        def tint(col: QColor, alpha: int, lighter: int = 100) -> QColor:
            out = QColor(col).lighter(lighter) if lighter != 100 else QColor(col)
            out.setAlpha(max(0, min(255, alpha)))
            return out

        # 1) halo
        halo_r = radius * 1.95
        halo = QRadialGradient(c, c, halo_r)
        halo.setColorAt(0.0, tint(base, int(40 + 120 * g)))
        halo.setColorAt(0.5, tint(base, int(14 + 50 * g)))
        halo.setColorAt(1.0, tint(base, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(c, c), halo_r, halo_r)

        # 2) ondas al hablar
        p.setBrush(Qt.BrushStyle.NoBrush)
        for born in self._ripples:
            k = (now - born) / 1.3
            pen = QPen(tint(base, int(130 * (1 - k) ** 2)), 0.6 + 2.4 * (1 - k))
            p.setPen(pen)
            rr = radius + 8 + 54 * k
            p.drawEllipse(QPointF(c, c), rr, rr)

        # 3) ecualizador circular (al hablar y al escuchar)
        bars_alpha = min(1.0, v * 1.7)
        if bars_alpha > 0.04:
            nb = 56
            for i in range(nb):
                ang = 2 * math.pi * i / nb + t * 0.22
                amp = v * (0.30 + 0.70 * abs(math.sin(i * 0.93 + t * 11.0 + (i % 5) * 0.8)))
                r0 = radius + 12
                r1 = r0 + 3 + 21 * amp
                pen = QPen(tint(base, int((70 + 170 * amp) * bars_alpha), 115), 2.4)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                ca, sa = math.cos(ang), math.sin(ang)
                p.drawLine(QPointF(c + r0 * ca, c + r0 * sa), QPointF(c + r1 * ca, c + r1 * sa))

        # 4) anillo orbital: la mitad de atrás va detrás de la esfera
        rx, ry = radius + 30, (radius + 30) * 0.30
        tilt = -24 + 7 * math.sin(t * 0.5)

        def orbit(front: bool) -> None:
            p.save()
            p.translate(c, c)
            p.rotate(tilt)
            rect = QRectF(-rx, -ry, rx * 2, ry * 2)
            soft = QPen(tint(base, int((40 if not front else 70) + 60 * g)), 1.2)
            p.setPen(soft)
            start, span = (180, 180) if front else (0, 180)  # abajo = frente, arriba = fondo
            p.drawArc(rect, start * 16, span * 16)
            dash = QPen(tint(base, int((90 if not front else 190) + 60 * g), 120), 2.0 + 1.2 * g)
            dash.setDashPattern([5.0, 9.0])
            dash.setDashOffset(-self._angle * 22)
            dash.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(dash)
            p.drawArc(rect, start * 16, span * 16)
            p.restore()

        orbit(front=False)

        # 5) cuerpo de la esfera
        body = self._body_path(c, radius, t, v)
        fill = QRadialGradient(QPointF(c - radius * 0.32, c - radius * 0.38), radius * 1.55,
                               QPointF(c - radius * 0.32, c - radius * 0.38))
        fill.setColorAt(0.0, tint(base, 245, 175))
        fill.setColorAt(0.30, tint(base, 215, 105))
        fill.setColorAt(0.75, tint(QColor(base).darker(260), 235))
        fill.setColorAt(1.0, tint(QColor(base).darker(420), 245))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawPath(body)

        # 6) interior: icosaedro de líneas y núcleo de luz (recortado a la esfera)
        p.save()
        p.setClipPath(body)
        pts = geometry.project(self._angle * 0.8, radius * 0.66, self.SIZE)
        edge = QPen(tint(base, int(55 + 110 * g), 190), 1.0)
        p.setPen(edge)
        for i, j in geometry.EDGES:
            p.drawLine(QPointF(pts[i][0], pts[i][1]), QPointF(pts[j][0], pts[j][1]))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tint(base, int(120 + 100 * g), 200))
        for x, y, z in pts:
            dot = 1.2 + 0.9 * (z + 1) / 2
            p.drawEllipse(QPointF(x, y), dot, dot)
        core_r = radius * (0.50 + 0.38 * v)
        core = QRadialGradient(c, c, core_r)
        core.setColorAt(0.0, QColor(255, 255, 255, int(90 + 150 * min(1.0, g + v * 0.4))))
        core.setColorAt(0.45, tint(base, int(70 + 110 * g), 160))
        core.setColorAt(1.0, tint(base, 0))
        p.setBrush(core)
        p.drawEllipse(QPointF(c, c), core_r, core_r)
        p.restore()

        # 7) borde luminoso y brillo especular
        rim = QPen(tint(base, int(130 + 110 * g), 150), 1.4 + 1.6 * v)
        p.setPen(rim)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(body)
        p.save()
        p.translate(c - radius * 0.36, c - radius * 0.46)
        p.rotate(-32)
        spec = QRadialGradient(0, 0, radius * 0.34)
        spec.setColorAt(0.0, QColor(255, 255, 255, 120))
        spec.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(spec)
        p.drawEllipse(QRectF(-radius * 0.30, -radius * 0.17, radius * 0.60, radius * 0.34))
        p.restore()

        # 8) mitad delantera del anillo (pasa por delante de la esfera)
        orbit(front=True)

        # 9) estado
        state = {"idle": "EN LÍNEA", "thinking": "PROCESANDO", "speaking": "HABLANDO",
                 "listening": "ESCUCHANDO"}.get(self.mode, "ARK AI")
        p.setPen(QColor(base))
        font = p.font()
        font.setPointSize(8)
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(0, 277, self.SIZE, 18), Qt.AlignmentFlag.AlignCenter, state)
        p.end()

    # -------------------------------------------------------------- interacción
    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.globalPosition().toPoint()
            self._manual_last = self._press
            self._dragging = False

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if self._press is None:
            return
        cur = e.globalPosition().toPoint()
        if not self._dragging and (cur - self._press).manhattanLength() > 8:
            self._dragging = True
            handle = self.windowHandle()
            self._manual = not (handle is not None and handle.startSystemMove())
        elif self._dragging and self._manual and self._manual_last is not None:
            self.move(self.pos() + (cur - self._manual_last))
        self._manual_last = cur

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self._press is not None:
            was_drag = self._dragging
            self._press, self._dragging = None, False
            if was_drag:
                self._save_position()
            else:
                self.toggle_listening()

    def toggle_listening(self) -> None:
        if not self._recording:
            def started(ok, data):
                if ok:
                    self._recording = True
                else:
                    self.caption.show_text(str(data), 7000)
            self.client.call("stt_start", started)
            return
        self._recording = False
        self.caption.show_text("…")

        def stopped(ok, data):
            if not ok:
                self.caption.show_text(str(data), 7000)
                return
            text = (data.get("text") or "").strip()
            if not text:
                self.caption.show_text("No te escuché bien. Intenta de nuevo.", 5000)
                return

            def sent(ok2, d2):
                if ok2:
                    self._cid = d2.get("conversation_id")
                else:
                    self.caption.show_text(str(d2), 7000)
            extra = {"conversation_id": self._cid} if self._cid else {}
            self.client.call("chat", sent, text=text, source="voice", **extra)

        self.client.call("stt_stop", stopped)

    def contextMenuEvent(self, e) -> None:  # noqa: N802
        menu = QMenu(self)
        menu.addAction("Abrir chat", self.open_chat)
        menu.addAction("Dejar de grabar" if self._recording else "Hablar (micrófono)", self.toggle_listening)
        menu.addAction("Callar / cancelar", lambda: self.client.call("cancel"))
        voice = menu.addAction("Responder con voz")
        voice.setCheckable(True)
        voice.setChecked(self._tts_enabled)
        voice.toggled.connect(self._set_voice)
        menu.addAction("Probar la voz", self._test_voice)
        colors = menu.addMenu("Color")
        for name, col in COLORS.items():
            colors.addAction(name, lambda c=col: setattr(self, "color", c))
        menu.addSeparator()
        menu.addAction("Cerrar la figura (el asistente sigue activo)", QApplication.quit)
        menu.addAction("Apagar ARK AI por completo", self._shutdown)
        menu.exec(e.globalPos())

    def _set_voice(self, on: bool) -> None:
        self._tts_enabled = on
        self.client.call("set_settings", lambda ok, d: None if ok else self.caption.show_text(str(d), 7000),
                         values={"tts_enabled": on})

    def _test_voice(self) -> None:
        def done(ok, d) -> None:
            if not ok:
                self.caption.show_text(str(d), 8000)
        self.client.call("speak", done, text="Hola, soy ARK AI. Ya puedo hablar contigo.")

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802
        self.open_chat()

    @staticmethod
    def open_chat() -> None:
        subprocess.Popen([sys.executable, "-m", "ark_ai", "chat"], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _shutdown(self) -> None:
        self.client.call("shutdown", lambda ok, d: QApplication.quit())
        QTimer.singleShot(1500, QApplication.quit)

    # ---------------------------------------------------------------- posición
    def _restore_position(self) -> None:
        raw = QSettings("ARK NOVUM", "ARK AI").value("orb/pos", "")
        try:
            x, y = (int(v) for v in str(raw).split(","))
            self.move(x, y)
        except ValueError:
            screen = QApplication.primaryScreen().availableGeometry()
            self.move(screen.right() - self.SIZE - 30, screen.bottom() - self.SIZE - 30)

    def _save_position(self) -> None:
        QSettings("ARK NOVUM", "ARK AI").setValue("orb/pos", f"{self.x()},{self.y()}")

    def moveEvent(self, e) -> None:  # noqa: N802
        super().moveEvent(e)
        self.caption.move(self.x() - 20, self.y() + self.SIZE - 20)

    def closeEvent(self, e) -> None:  # noqa: N802
        self._save_position()
        self.caption.hide()
        super().closeEvent(e)
