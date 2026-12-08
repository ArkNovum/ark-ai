"""Pestañas de configuración. Las usan el asistente de bienvenida y la ventana de Ajustes.

Cada pestaña tiene:  load()  -> pide los datos al cerebro y rellena el formulario
                     save(done) -> guarda; llama done(ok, mensaje) al terminar
"""
from __future__ import annotations

import shlex
import shutil
import sys
from typing import Callable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
    QRadioButton, QSpinBox, QVBoxLayout, QWidget,
)

from ark_ai.ui import theme
from ark_ai.ui.client import DaemonClient

Done = Callable[[bool, str], None]


def installed_windows_apps() -> list[tuple[str, str]]:
    """Lee los accesos (.lnk) del menú Inicio. Se abren con el Explorador, que sabe resolverlos."""
    import os
    roots = [Path(os.environ.get("ProgramData", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
             Path(os.environ.get("APPDATA", str(Path.home() / "AppData/Roaming"))) / "Microsoft/Windows/Start Menu/Programs"]
    found: dict[str, str] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*.lnk"):
            name = path.stem
            if any(w in name.lower() for w in ("uninstall", "desinstalar", "readme", "léeme", "leeme")):
                continue
            found.setdefault(name, f'explorer "{path}"')
    return sorted(found.items(), key=lambda pair: pair[0].casefold())


def installed_desktop_apps() -> list[tuple[str, str]]:
    """Lee lanzadores .desktop visibles y conserva solo ejecutables disponibles."""
    if sys.platform == "win32":
        return installed_windows_apps()
    roots = [Path.home() / ".local/share/applications", Path("/usr/share/applications"),
             Path("/usr/local/share/applications"), Path("/var/lib/flatpak/exports/share/applications"),
             Path.home() / ".local/share/flatpak/exports/share/applications"]
    found: dict[str, str] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*.desktop"):
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            values = {}
            in_entry = False
            for line in lines:
                if line.strip() == "[Desktop Entry]":
                    in_entry = True
                    continue
                if line.startswith("["):
                    in_entry = False
                if in_entry and "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    values[k] = v.strip()
            if values.get("Type") != "Application" or values.get("NoDisplay") == "true" \
                    or values.get("Hidden") == "true" or values.get("Terminal") == "true":
                continue
            name = values.get("Name") or path.stem
            try:
                argv = [part for part in shlex.split(values.get("Exec", "")) if "%" not in part]
            except ValueError:
                continue
            if not argv or not shutil.which(argv[0]):
                continue
            command = shlex.join(argv)
            found.setdefault(name, command)
    return sorted(found.items(), key=lambda pair: pair[0].casefold())


def run_chain(steps: list[Callable[[Done], None]], finish: Done) -> None:
    """Ejecuta pasos asíncronos uno tras otro; se detiene en el primer error."""
    def run(i: int) -> None:
        if i == len(steps):
            finish(True, "")
            return

        def done(ok: bool, msg: str) -> None:
            if not ok:
                finish(False, msg)
            else:
                run(i + 1)
        steps[i](done)
    run(0)


def label(text: str, name: str = "") -> QLabel:
    lb = QLabel(text)
    lb.setWordWrap(True)
    if name:
        lb.setObjectName(name)
    return lb


def ensure_unlocked(client: DaemonClient, parent: QWidget, then: Done) -> None:
    """Si el almacén de claves está bloqueado (modo archivo cifrado), pide la contraseña maestra."""
    def got(ok: bool, st) -> None:
        if not ok:
            then(False, str(st))
            return
        if not st["secrets"]["locked"]:
            then(True, "")
            return
        text, accepted = QInputDialog.getText(
            parent, "Contraseña maestra",
            "Tus claves de API se guardan cifradas en un archivo.\n"
            "Escribe tu contraseña maestra (si es la primera vez, elige una de al menos 8 caracteres).\n"
            "No se guarda en ningún sitio: si la olvidas tendrás que volver a poner tus claves.",
            QLineEdit.EchoMode.Password)
        if not accepted:
            then(False, "Sin la contraseña maestra no puedo guardar ni usar tus claves.")
            return
        client.call("unlock_secrets", lambda ok2, d: then(ok2, "" if ok2 else str(d)), passphrase=text)
    client.call("get_state", got)


# ============================================================= personalidad
class VersionsDialog(QDialog):
    def __init__(self, client: DaemonClient, parent: QWidget, on_restored: Callable[[], None]):
        super().__init__(parent)
        self.client, self.on_restored = client, on_restored
        self.setWindowTitle("Historial de personalidad")
        self.resize(460, 340)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Cada vez que cambias la personalidad se guarda una versión. "
                            "Restaurar una versión antigua crea una versión nueva con esos datos."))
        self.list = QListWidget()
        lay.addWidget(self.list)
        row = QHBoxLayout()
        self.btn = QPushButton("Restaurar la versión elegida")
        self.btn.clicked.connect(self._restore)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.accept)
        row.addWidget(self.btn)
        row.addWidget(close)
        lay.addLayout(row)
        client.call("personality_versions", self._loaded)

    def _loaded(self, ok: bool, data) -> None:
        if not ok:
            return
        for v in data:
            it = QListWidgetItem(f"Versión {v['version']} · {v['assistant_name']} · {v['created_at'][:16].replace('T', ' ')}")
            it.setData(Qt.ItemDataRole.UserRole, v["version"])
            self.list.addItem(it)

    def _restore(self) -> None:
        it = self.list.currentItem()
        if it is None:
            return
        self.client.call("restore_personality", self._restored, version=it.data(Qt.ItemDataRole.UserRole))

    def _restored(self, ok: bool, data) -> None:
        if ok:
            self.on_restored()
            self.accept()
        else:
            QMessageBox.warning(self, "ARK AI", str(data))


class PersonalityTab(QWidget):
    def __init__(self, client: DaemonClient, with_history: bool = True):
        super().__init__()
        self.client = client
        lay = QVBoxLayout(self)
        lay.addWidget(label("Tu asistente", "title"))
        lay.addWidget(label("Aquí decides cómo se llama tu asistente, cómo te llama a ti y cómo se comporta. "
                            "Puedes cambiarlo cuando quieras: se aplica desde el siguiente mensaje.", "muted"))
        form = QFormLayout()
        self.assistant_name = QLineEdit()
        self.assistant_name.setPlaceholderText("Ej.: Nova, Jarvis, Luna…")
        self.assistant_name.setMaxLength(40)
        self.user_name = QLineEdit()
        self.user_name.setPlaceholderText("Ej.: Andrés, jefe, capitán…")
        self.user_name.setMaxLength(40)
        self.tone = QComboBox()
        for k, v in theme.TONE_LABELS.items():
            self.tone.addItem(v, k)
        self.language = QComboBox()
        for k, v in theme.LANGUAGE_LABELS.items():
            self.language.addItem(v, k)
        self.personality = QPlainTextEdit()
        self.personality.setPlaceholderText("Cuéntale cómo quieres que sea: curioso, paciente, con humor seco, "
                                            "que me explique como a un amigo…")
        self.personality.setFixedHeight(90)
        self.rules = QPlainTextEdit()
        self.rules.setPlaceholderText("Reglas de estilo: respuestas cortas, sin emojis, tutéame…")
        self.rules.setFixedHeight(70)
        form.addRow("Nombre del asistente:", self.assistant_name)
        form.addRow("Cómo te llama a ti:", self.user_name)
        form.addRow("Tono:", self.tone)
        form.addRow("Idioma:", self.language)
        form.addRow("Personalidad:", self.personality)
        form.addRow("Reglas de estilo:", self.rules)
        lay.addLayout(form)
        lay.addWidget(label("Nota: la personalidad solo cambia el estilo. Las reglas de seguridad de ARK AI "
                            "no se pueden modificar desde aquí.", "muted"))
        if with_history:
            btn = QPushButton("Ver historial de versiones…")
            btn.clicked.connect(lambda: VersionsDialog(client, self, self.load).exec())
            lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)

    def load(self) -> None:
        self.client.call("get_personality", self._loaded)

    def _loaded(self, ok: bool, data) -> None:
        if not ok or not data.get("current"):
            return
        c = data["current"]
        self.assistant_name.setText(c["assistant_name"])
        self.user_name.setText(c["user_call_name"])
        self.personality.setPlainText(c["personality"])
        self.rules.setPlainText(c["rules"])
        self.tone.setCurrentIndex(max(0, self.tone.findData(c["tone"])))
        self.language.setCurrentIndex(max(0, self.language.findData(c["language"])))

    def save(self, done: Done) -> None:
        fields = {
            "assistant_name": self.assistant_name.text(), "user_call_name": self.user_name.text(),
            "tone": self.tone.currentData(), "language": self.language.currentData(),
            "personality": self.personality.toPlainText(), "rules": self.rules.toPlainText(),
        }
        self.client.call("save_personality", lambda ok, d: done(ok, "" if ok else str(d)), fields=fields)


# ==================================================================== cerebro
CLOUD = ["openai", "anthropic", "google", "xai", "custom"]
CLOUD_LABELS = {"openai": "OpenAI", "anthropic": "Anthropic (Claude)", "google": "Google (Gemini)",
                "xai": "Grok (xAI)", "custom": "Otro compatible con OpenAI (DeepSeek, OpenRouter…)"}


class BrainTab(QWidget):
    def __init__(self, client: DaemonClient):
        super().__init__()
        self.client = client
        self._settings: dict = {}
        lay = QVBoxLayout(self)
        lay.addWidget(label("Cerebro", "title"))
        lay.addWidget(label("Elige quién piensa por tu asistente: un modelo que ya tengas en tu PC con Ollama "
                            "(gratis y privado) o un servicio en la nube con TU propia clave de API.", "muted"))
        self.r_local = QRadioButton("Modelo local (Ollama)")
        self.r_cloud = QRadioButton("Servicio en la nube (con mi clave de API)")
        lay.addWidget(self.r_local)

        self.g_local = QGroupBox("Modelos de Ollama detectados en este equipo")
        gl = QVBoxLayout(self.g_local)
        row = QHBoxLayout()
        self.ollama_url = QLineEdit("http://127.0.0.1:11434")
        btn = QPushButton("Buscar modelos")
        btn.clicked.connect(self.detect)
        row.addWidget(QLabel("Dirección de Ollama:"))
        row.addWidget(self.ollama_url, 1)
        row.addWidget(btn)
        gl.addLayout(row)
        self.models_list = QListWidget()
        self.models_list.setMinimumHeight(110)
        gl.addWidget(self.models_list)
        self.local_hint = label("", "muted")
        gl.addWidget(self.local_hint)
        self.vision = QComboBox()
        self.vision.addItem("Ninguno (sin análisis de imágenes ni video)", "")
        gl.addWidget(label("Modelo para entender imágenes y video (opcional, también local):"))
        gl.addWidget(self.vision)
        lay.addWidget(self.g_local)

        lay.addWidget(self.r_cloud)
        self.g_cloud = QGroupBox("Servicio en la nube")
        form = QFormLayout(self.g_cloud)
        self.provider = QComboBox()
        for p in CLOUD:
            self.provider.addItem(CLOUD_LABELS[p], p)
        self.provider.currentIndexChanged.connect(self._provider_changed)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Pega aquí tu clave de API")
        self.base_url = QLineEdit()
        self.base_url.setPlaceholderText("https://api.ejemplo.com/v1")
        self.model = QComboBox()
        self.model.setEditable(True)
        row2 = QHBoxLayout()
        b1, b2 = QPushButton("Cargar modelos"), QPushButton("Probar conexión")
        b1.clicked.connect(self.load_models)
        b2.clicked.connect(self.test)
        row2.addWidget(b1)
        row2.addWidget(b2)
        self.cloud_status = label("")
        form.addRow("Servicio:", self.provider)
        form.addRow("Clave de API:", self.key)
        form.addRow("Dirección (solo «otro»):", self.base_url)
        form.addRow("Modelo:", self.model)
        form.addRow("", row2)
        form.addRow("", self.cloud_status)
        lay.addWidget(self.g_cloud)
        behavior = QGroupBox("Forma de respuesta")
        behavior_lay = QVBoxLayout(behavior)
        self.direct = QCheckBox("Responder directamente y no mostrar razonamiento paso a paso")
        self.direct.setChecked(True)
        behavior_lay.addWidget(self.direct)
        behavior_lay.addWidget(label("Se envía como instrucción al modelo local o de API. Cada servicio puede "
                                     "tener controles propios para su proceso interno.", "muted"))
        lay.addWidget(behavior)
        lay.addWidget(label("Tu clave se guarda en el llavero de tu sistema (o en un archivo cifrado). "
                            "Los gastos de la nube corren por tu cuenta con ese proveedor.", "muted"))
        lay.addStretch(1)
        self.r_local.toggled.connect(self._mode_changed)
        self.r_local.setChecked(True)
        self._mode_changed()

    # ------------------------------------------------------------- utilidades
    def _mode_changed(self) -> None:
        local = self.r_local.isChecked()
        self.g_local.setEnabled(local)
        self.g_cloud.setEnabled(not local)
        if local and self.models_list.count() == 0:
            self.detect()

    def _provider_changed(self) -> None:
        p = self.provider.currentData()
        self.base_url.setEnabled(p == "custom")
        self.base_url.setText(self._settings.get("base_urls", {}).get(p, "") if p == "custom" else "")
        has = self._settings.get("has_key", {}).get(p)
        self.key.clear()
        self.key.setPlaceholderText("Clave guardada ✔ (escribe otra solo si quieres cambiarla)" if has
                                    else "Pega aquí tu clave de API")
        self.model.clear()
        saved = self._settings.get("models", {}).get(p, "")
        if saved:
            self.model.addItem(saved)
        self.model.setCurrentText(saved)
        self.cloud_status.setText("")

    def _status(self, text: str, ok: bool | None = None) -> None:
        self.cloud_status.setText(text)
        self.cloud_status.setObjectName("ok" if ok else "error" if ok is False else "")
        self.cloud_status.setStyleSheet("")
        self.cloud_status.style().unpolish(self.cloud_status)
        self.cloud_status.style().polish(self.cloud_status)

    # -------------------------------------------------------------------- local
    def detect(self) -> None:
        self.local_hint.setText("Buscando…")
        self.client.call("set_settings", lambda ok, d: self.client.call("detect_ollama", self._detected),
                         values={"base_urls": {"ollama": self.ollama_url.text().strip() or "http://127.0.0.1:11434"}})

    def _detected(self, ok: bool, det) -> None:
        if not ok:
            self.local_hint.setText(str(det))
            return
        current = self._settings.get("models", {}).get("ollama", "")
        self.models_list.clear()
        self.vision.clear()
        self.vision.addItem("Ninguno (sin análisis de imágenes ni video)", "")
        for m in det["models"]:
            it = QListWidgetItem(f"{m['name']}   ·   {m['size_bytes'] / 1e9:.1f} GB   ·   {m['fit']}")
            it.setData(Qt.ItemDataRole.UserRole, m["name"])
            self.models_list.addItem(it)
            if m["name"] == current:
                self.models_list.setCurrentItem(it)
            if m["vision"]:
                self.vision.addItem(f"{m['name']} (visión)", m["name"])
        if self.models_list.currentItem() is None and self.models_list.count():
            self.models_list.setCurrentRow(0)
        vis = self._settings.get("vision_model", "")
        self.vision.setCurrentIndex(max(0, self.vision.findData(vis)))
        gpu = f"GPU NVIDIA con {det['vram_mb']} MB de VRAM. " if det.get("vram_mb") else ""
        self.local_hint.setText(det["hint"] or f"{gpu}{len(det['models'])} modelo(s) encontrado(s).")

    # -------------------------------------------------------------------- nube
    def _with_key(self, then: Done) -> None:
        """Guarda la clave escrita (si hay) antes de probar o cargar modelos."""
        key = self.key.text().strip()
        p = self.provider.currentData()
        if not key:
            then(True, "")
            return

        def save_key(ok: bool, msg: str) -> None:
            if not ok:
                then(False, msg)
                return

            def stored(ok2: bool, d) -> None:
                if ok2:
                    self.key.clear()
                    self._settings.setdefault("has_key", {})[p] = True
                    self.key.setPlaceholderText("Clave guardada ✔")
                then(ok2, "" if ok2 else str(d))
            self.client.call("set_api_key", stored, provider=p, key=key)
        ensure_unlocked(self.client, self, save_key)

    def _apply_custom_url(self, then: Done) -> None:
        if self.provider.currentData() != "custom":
            then(True, "")
            return
        self.client.call("set_settings", lambda ok, d: then(ok, "" if ok else str(d)),
                         values={"base_urls": {"custom": self.base_url.text().strip()}})

    def load_models(self) -> None:
        self._status("Consultando…")

        def go(ok: bool, msg: str) -> None:
            if not ok:
                self._status(msg, False)
                return
            self._apply_custom_url(lambda ok2, m2: self.client.call("list_models", self._models, provider=self.provider.currentData())
                                   if ok2 else self._status(m2, False))
        self._with_key(go)

    def _models(self, ok: bool, data) -> None:
        if not ok:
            self._status(str(data), False)
            return
        cur = self.model.currentText()
        self.model.clear()
        self.model.addItems(data)
        self.model.setCurrentText(cur if cur in data else (data[0] if data else ""))
        self._status(f"{len(data)} modelos disponibles.", True)

    def test(self) -> None:
        self._status("Probando…")

        def go(ok: bool, msg: str) -> None:
            if not ok:
                self._status(msg, False)
                return
            self._apply_custom_url(lambda ok2, m2: self.client.call(
                "test_provider", lambda ok3, d3: self._status("Conexión correcta ✔" if ok3 else str(d3), ok3),
                provider=self.provider.currentData()) if ok2 else self._status(m2, False))
        self._with_key(go)

    # ----------------------------------------------------------------- carga/guardado
    def load(self) -> None:
        self.client.call("get_settings", self._loaded)

    def _loaded(self, ok: bool, s) -> None:
        if not ok:
            return
        self._settings = s
        self.ollama_url.setText(s["base_urls"].get("ollama", "http://127.0.0.1:11434"))
        self.direct.setChecked(s.get("direct_responses", True))
        prov = s["provider"]
        if prov in CLOUD:
            self.r_cloud.setChecked(True)
            self.provider.setCurrentIndex(CLOUD.index(prov))
        else:
            self.r_local.setChecked(True)
        self._provider_changed()
        if self.r_local.isChecked():
            self.detect()

    def save(self, done: Done) -> None:
        if self.r_local.isChecked():
            item = self.models_list.currentItem()
            if item is None:
                done(False, "Elige un modelo de Ollama de la lista (o cambia a un servicio en la nube).")
                return
            values = {"provider": "ollama", "models": {"ollama": item.data(Qt.ItemDataRole.UserRole)},
                      "base_urls": {"ollama": self.ollama_url.text().strip() or "http://127.0.0.1:11434"},
                      "vision_model": self.vision.currentData() or "",
                      "direct_responses": self.direct.isChecked()}
            self.client.call("set_settings", lambda ok, d: done(ok, "" if ok else str(d)), values=values)
            return
        p = self.provider.currentData()
        model = self.model.currentText().strip()
        if not model:
            done(False, "Escribe o carga el modelo que quieres usar.")
            return
        steps = [self._with_key, self._apply_custom_url]

        def final(done_cb: Done) -> None:
            self.client.call("set_settings", lambda ok, d: done_cb(ok, "" if ok else str(d)),
                             values={"provider": p, "models": {p: model},
                                     "direct_responses": self.direct.isChecked()})
        steps.append(final)
        run_chain(steps, done)


# ================================================================== permisos
class PermissionsTab(QWidget):
    def __init__(self, client: DaemonClient, onboarding: bool = False):
        super().__init__()
        self.client = client
        self._autostart_initial = False
        lay = QVBoxLayout(self)
        lay.addWidget(label("Permisos y seguridad", "title"))
        lay.addWidget(label("Tu asistente solo puede tocar lo que tú autorices aquí. Acciones que modifican "
                            "archivos o tu equipo siempre te piden confirmación.", "muted"))
        g = QGroupBox("Carpetas que puede leer y escribir")
        gl = QVBoxLayout(g)
        self.folders = QListWidget()
        self.folders.setMinimumHeight(100)
        gl.addWidget(self.folders)
        row = QHBoxLayout()
        add, rem = QPushButton("Añadir carpeta…"), QPushButton("Quitar")
        add.clicked.connect(self._add_folder)
        rem.clicked.connect(lambda: ([self.folders.takeItem(self.folders.row(i)) for i in self.folders.selectedItems()],
                                     self._refresh_save_combo()))
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        gl.addLayout(row)
        save_row = QHBoxLayout()
        save_row.addWidget(QLabel("Guardar archivos nuevos en:"))
        self.save_folder = QComboBox()
        self.save_folder.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.save_folder.setMinimumContentsLength(28)
        save_row.addWidget(self.save_folder, 1)
        gl.addLayout(save_row)
        gl.addWidget(label("Si no le dices otra carpeta (por ejemplo «en el Escritorio»), los documentos, imágenes y audios "
                           "se guardan aquí. Antes de guardar, siempre verás la ruta exacta y podrás cambiarla.", "muted"))
        lay.addWidget(g)

        g2 = QGroupBox("Aplicaciones que puede abrir (lista blanca)")
        gl2 = QVBoxLayout(g2)
        self.apps = QListWidget()
        self.apps.setMinimumHeight(96)
        gl2.addWidget(self.apps)
        self.installed_apps = QComboBox()
        self.installed_apps.setMinimumContentsLength(30)
        self.installed_apps.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.installed_apps.addItem("Buscando aplicaciones instaladas…", None)
        row2 = QHBoxLayout()
        add2, rem2 = QPushButton("Permitir aplicación elegida"), QPushButton("Quitar")
        reload_apps = QPushButton("Actualizar lista")
        add2.clicked.connect(self._add_app)
        rem2.clicked.connect(lambda: [self.apps.takeItem(self.apps.row(i)) for i in self.apps.selectedItems()])
        reload_apps.clicked.connect(self._load_installed_apps)
        gl2.addWidget(self.installed_apps)
        row2.addWidget(reload_apps)
        row2.addWidget(add2)
        row2.addWidget(rem2)
        row2.addStretch(1)
        gl2.addLayout(row2)
        lay.addWidget(g2)

        g3 = QGroupBox("Internet")
        f3 = QFormLayout(g3)
        self.web = QCheckBox("Permitir que busque en la web y lea páginas")
        self.engine = QComboBox()
        self.engine.addItem("DuckDuckGo (sin clave)", "duckduckgo")
        self.engine.addItem("Brave Search (con mi clave)", "brave")
        self.brave_key = QLineEdit()
        self.brave_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.brave_key.setPlaceholderText("Clave de Brave Search (opcional)")
        f3.addRow(self.web)
        f3.addRow("Buscador:", self.engine)
        f3.addRow("Clave:", self.brave_key)
        lay.addWidget(g3)

        g4 = QGroupBox("Privacidad")
        f4 = QFormLayout(g4)
        self.confirm_reads = QCheckBox("Preguntarme antes de enviar el contenido de mis archivos a un servicio en la nube")
        self.redact = QCheckBox("Censurar claves y contraseñas del contenido que se envía al modelo")
        self.retention = QSpinBox()
        self.retention.setRange(0, 3650)
        self.retention.setSpecialValueText("Nunca")
        self.retention.setSuffix(" días")
        f4.addRow(self.confirm_reads)
        f4.addRow(self.redact)
        f4.addRow("Borrar conversaciones con más de:", self.retention)
        export = QPushButton("Exportar mis datos…")
        export.clicked.connect(self._export)
        f4.addRow(export)
        f4.addRow(label("Con Ollama (local) nada sale de tu equipo. ARK AI no envía telemetría. En la terminal: "
                        "«ark-ai privacy» muestra qué se guarda y dónde.", "muted"))
        lay.addWidget(g4)

        text = ("Iniciar la figura del asistente automáticamente al encender el PC"
                if not onboarding else
                "Sí, quiero que el asistente arranque solo al iniciar sesión (puedes cambiarlo luego en Ajustes)")
        self.autostart = QCheckBox(text)
        lay.addWidget(self.autostart)
        lay.addWidget(label("El arranque automático no usa permisos de administrador: solo crea un servicio de "
                            "usuario y/o una entrada de inicio en tu sesión.", "muted"))
        lay.addStretch(1)

    def _add_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Elige una carpeta que el asistente pueda usar")
        if d:
            self.folders.addItem(d)
            self._refresh_save_combo()

    def _refresh_save_combo(self, selected: str | None = None) -> None:
        current = selected if selected is not None else self.save_folder.currentData()
        self.save_folder.clear()
        self.save_folder.addItem("La primera carpeta de la lista", "")
        for i in range(self.folders.count()):
            self.save_folder.addItem(self.folders.item(i).text(), self.folders.item(i).text())
        idx = self.save_folder.findData(current or "")
        self.save_folder.setCurrentIndex(max(idx, 0))

    def _export(self) -> None:
        def done(ok: bool, d) -> None:
            if ok:
                QMessageBox.information(self, "ARK AI", f"Tus datos se guardaron en:\n{d['path']}\n\n"
                                                         "Solo tú puedes leer ese archivo. No incluye claves de API.")
            else:
                QMessageBox.warning(self, "ARK AI", str(d))
        self.client.call("export_data", done)

    def _load_installed_apps(self) -> None:
        current = self.installed_apps.currentData()
        self.installed_apps.clear()
        apps = installed_desktop_apps()
        if not apps:
            self.installed_apps.addItem("No se encontraron lanzadores de aplicaciones", None)
            return
        for name, command in apps:
            self.installed_apps.addItem(f"{name}  ·  {command}", (name, command))
        if current:
            index = self.installed_apps.findData(current)
            if index >= 0:
                self.installed_apps.setCurrentIndex(index)

    def _add_app(self) -> None:
        selected = self.installed_apps.currentData()
        if not selected:
            QMessageBox.information(self, "ARK AI", "Elige una aplicación instalada de la lista.")
            return
        name, command = selected
        for i in range(self.apps.count()):
            if self.apps.item(i).text().partition(" = ")[0] == name:
                return
        self.apps.addItem(f"{name} = {command}")

    def load(self) -> None:
        self._load_installed_apps()
        self.client.call("get_settings", self._loaded)
        self.client.call("autostart_status", lambda ok, d: self._set_autostart(d) if ok else None)

    def _set_autostart(self, st: dict) -> None:
        self._autostart_initial = bool(st.get("enabled"))
        self.autostart.setChecked(self._autostart_initial)

    def _loaded(self, ok: bool, s) -> None:
        if not ok:
            return
        self.folders.clear()
        self.folders.addItems(s["allowed_folders"])
        self._refresh_save_combo(s.get("save_folder", ""))
        self.confirm_reads.setChecked(s.get("confirm_cloud_reads", True))
        self.redact.setChecked(s.get("redact_secrets", True))
        self.retention.setValue(s.get("retention_days", 0))
        self.apps.clear()
        self.apps.addItems([f"{k} = {v}" for k, v in s["allowed_apps"].items()])
        self.web.setChecked(s["web_enabled"])
        self.engine.setCurrentIndex(max(0, self.engine.findData(s["search_engine"])))
        self.brave_key.setPlaceholderText("Clave guardada ✔" if s["has_key"].get("brave") else "Clave de Brave Search (opcional)")

    def save(self, done: Done) -> None:
        apps = {}
        for i in range(self.apps.count()):
            name, _, cmd = self.apps.item(i).text().partition(" = ")
            apps[name] = cmd
        values = {"allowed_folders": [self.folders.item(i).text() for i in range(self.folders.count())],
                  "allowed_apps": apps, "web_enabled": self.web.isChecked(),
                  "search_engine": self.engine.currentData(), "save_folder": self.save_folder.currentData() or "",
                  "confirm_cloud_reads": self.confirm_reads.isChecked(), "redact_secrets": self.redact.isChecked(),
                  "retention_days": self.retention.value()}

        def settings_step(cb: Done) -> None:
            self.client.call("set_settings", lambda ok, d: cb(ok, "" if ok else str(d)), values=values)

        def brave_step(cb: Done) -> None:
            key = self.brave_key.text().strip()
            if not key:
                cb(True, "")
                return

            def stored(ok: bool, d) -> None:
                if ok:
                    self.brave_key.clear()
                cb(ok, "" if ok else str(d))
            ensure_unlocked(self.client, self, lambda ok, m: self.client.call("set_api_key", stored, provider="brave", key=key)
                            if ok else cb(False, m))

        def autostart_step(cb: Done) -> None:
            want = self.autostart.isChecked()
            if want == self._autostart_initial:
                cb(True, "")
                return

            def changed(ok: bool, d) -> None:
                if ok:
                    self._autostart_initial = want
                cb(ok, "" if ok else str(d))
            self.client.call("autostart_set", changed, enabled=want)
        run_chain([settings_step, brave_step, autostart_step], done)


# ================================================================ multimedia
class MediaTab(QWidget):
    def __init__(self, client: DaemonClient):
        super().__init__()
        self.client = client
        lay = QVBoxLayout(self)
        lay.addWidget(label("Voz, imagen y video", "title"))
        lay.addWidget(label("Voz, imágenes vectoriales SVG y audio WAV se generan localmente. El análisis de "
                            "imágenes y video también es local. Para audio necesitas Piper; para guardar archivos, "
                            "autoriza una carpeta en Permisos.", "muted"))
        g = QGroupBox("Voz del asistente (texto a voz con Piper)")
        f = QFormLayout(g)
        self.tts = QCheckBox("Que el asistente lea sus respuestas en voz alta")
        self.piper = QLineEdit()
        self.piper.setPlaceholderText("Ruta del modelo de voz de Piper (.onnx)")
        b = QPushButton("Elegir…")
        b.clicked.connect(self._pick)
        row = QHBoxLayout()
        row.addWidget(self.piper, 1)
        row.addWidget(b)
        f.addRow(self.tts)
        f.addRow("Modelo de voz:", row)
        lay.addWidget(g)
        g2 = QGroupBox("Micrófono (voz a texto con faster-whisper)")
        f2 = QFormLayout(g2)
        self.stt = QComboBox()
        for k, v in (("tiny", "tiny (muy rápido, menos preciso)"), ("base", "base (recomendado)"),
                     ("small", "small (más preciso, más lento)"), ("medium", "medium (lento en CPU)")):
            self.stt.addItem(v, k)
        f2.addRow("Modelo:", self.stt)
        lay.addWidget(g2)
        g3 = QGroupBox("Imágenes con IA (opcional, en la nube)")
        f3 = QFormLayout(g3)
        self.image_model = QLineEdit()
        self.image_model.setPlaceholderText("Vacío = el modelo de imágenes predeterminado de tu proveedor")
        f3.addRow("Modelo de imágenes:", self.image_model)
        f3.addRow(label("Con OpenAI, Grok o Gemini el asistente puede generar imágenes realistas (puede tener costo en tu "
                        "cuenta). Con otros proveedores dibuja ilustraciones vectoriales.", "muted"))
        lay.addWidget(g3)
        self.caps = label("")
        lay.addWidget(self.caps)
        lay.addStretch(1)

    def _pick(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Modelo de voz de Piper", "", "Modelos Piper (*.onnx)")
        if path:
            self.piper.setText(path)

    def load(self) -> None:
        self.client.call("get_settings", self._loaded)
        self.client.call("capabilities", self._caps)

    def _loaded(self, ok: bool, s) -> None:
        if ok:
            self.tts.setChecked(s["tts_enabled"])
            self.piper.setText(s["piper_model"])
            self.stt.setCurrentIndex(max(0, self.stt.findData(s["stt_model"])))
            self.image_model.setText(s.get("image_model", ""))

    def _caps(self, ok: bool, c) -> None:
        if not ok:
            return
        names = {"stt": "Micrófono", "tts": "Voz", "vision": "Imágenes", "video": "Video"}
        lines = [f"{'✔' if v['available'] else '✘'} {names[k]}: {'disponible' if v['available'] else v['reason']}"
                 for k, v in c.items()]
        self.caps.setText("\n".join(lines))

    def save(self, done: Done) -> None:
        values = {"tts_enabled": self.tts.isChecked(), "piper_model": self.piper.text().strip(),
                  "stt_model": self.stt.currentData(), "image_model": self.image_model.text().strip()}
        self.client.call("set_settings", lambda ok, d: done(ok, "" if ok else str(d)), values=values)


# ===================================================================== uso
class UsageTab(QWidget):
    def __init__(self, client: DaemonClient):
        super().__init__()
        self.client = client
        lay = QVBoxLayout(self)
        lay.addWidget(label("Uso de tokens", "title"))
        lay.addWidget(label("Los tokens son lo que cobra el proveedor en la nube. Aquí ves cuántos llevas y puedes "
                            "poner un tope para no gastar de más (0 = sin límite).", "muted"))
        self.info = label("")
        lay.addWidget(self.info)
        f = QFormLayout()
        self.l_session = QSpinBox()
        self.l_session.setRange(0, 2_000_000_000)
        self.l_session.setSingleStep(10000)
        self.l_day = QSpinBox()
        self.l_day.setRange(0, 2_000_000_000)
        self.l_day.setSingleStep(10000)
        f.addRow("Límite por sesión:", self.l_session)
        f.addRow("Límite por día:", self.l_day)
        lay.addLayout(f)
        b = QPushButton("Reiniciar contador de la sesión")
        b.clicked.connect(lambda: self.client.call("reset_session_usage", lambda ok, d: self.load()))
        lay.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(label("Los números son los que informa el proveedor; si no informa, se estiman.", "muted"))
        lay.addStretch(1)

    def load(self) -> None:
        def got(ok: bool, u) -> None:
            if ok:
                self.info.setText(f"Esta sesión: {u['session_input']} de entrada + {u['session_output']} de salida "
                                  f"= {u['session_total']} tokens\nHoy: {u['today_total']} tokens")
                self.l_session.setValue(u["limit_session"])
                self.l_day.setValue(u["limit_day"])
        self.client.call("usage", got)

    def save(self, done: Done) -> None:
        self.client.call("set_settings", lambda ok, d: done(ok, "" if ok else str(d)),
                         values={"limit_tokens_session": self.l_session.value(), "limit_tokens_day": self.l_day.value()})


# ================================================================== memoria
class MemoryTab(QWidget):
    def __init__(self, client: DaemonClient):
        super().__init__()
        self.client = client
        lay = QVBoxLayout(self)
        lay.addWidget(label("Memoria de conversaciones", "title"))
        lay.addWidget(label("ARK AI guarda automáticamente un resumen local de cada conversación y lo incluye "
                            "como contexto al responder. No crea recuerdos aparte de tus conversaciones. "
                            "Borra una conversación desde el panel del chat para eliminar también su resumen.", "muted"))
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        refresh = QPushButton("Actualizar resúmenes")
        refresh.clicked.connect(self.load)
        lay.addWidget(refresh, 0, Qt.AlignmentFlag.AlignLeft)

    def save(self, done: Done) -> None:
        done(True, "")  # la memoria se guarda al instante, no hay nada pendiente

    def load(self) -> None:
        def got(ok: bool, data) -> None:
            self.list.clear()
            for item in data if ok else []:
                title = " ".join(str(item.get("title") or "Conversación").split())[:60]
                summary = str(item.get("summary") or "").replace("\n", " · ")
                it = QListWidgetItem(f"{title}\n{summary[:700]}")
                it.setToolTip(summary)
                self.list.addItem(it)
        self.client.call("list_conversation_summaries", got)


# ================================================================== sistema
class SystemTab(QWidget):
    def __init__(self, client: DaemonClient):
        super().__init__()
        self.client = client
        lay = QVBoxLayout(self)
        lay.addWidget(label("Sistema", "title"))
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        lay.addWidget(self.out, 1)
        row = QHBoxLayout()
        b1 = QPushButton("Revisar instalación")
        b1.clicked.connect(self.load)
        b2 = QPushButton("Restablecer todos mis datos…")
        b2.setObjectName("danger")
        b2.clicked.connect(self._reset)
        b3 = QPushButton("Apagar ARK AI")
        b3.clicked.connect(lambda: self.client.call("shutdown"))
        for b in (b1, b2, b3):
            row.addWidget(b)
        lay.addLayout(row)

    def save(self, done: Done) -> None:
        done(True, "")  # esta pestaña no tiene ajustes que guardar

    def load(self) -> None:
        icon = {"ok": "✔", "warn": "!", "fail": "✘"}

        def got(ok: bool, rows) -> None:
            self.out.setPlainText("\n".join(f"{icon[r['status']]}  {r['name']}: {r['detail']}" for r in rows) if ok else str(rows))
        self.client.call("doctor", got)

    def _reset(self) -> None:
        text, ok = QInputDialog.getText(self, "Restablecer datos",
                                        "Esto borra tu personalidad, historial, memoria, ajustes y claves.\n"
                                        "Escribe BORRAR para confirmar:")
        if ok and text.strip() == "BORRAR":
            self.client.call("reset_data", lambda ok2, d: QMessageBox.information(self, "ARK AI", "Datos borrados. Se abrirá el asistente de bienvenida.") if ok2
                             else QMessageBox.warning(self, "ARK AI", str(d)), confirm="BORRAR")
