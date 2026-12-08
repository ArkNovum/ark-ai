"""Diagnóstico (doctor) y restablecimiento de datos."""
from __future__ import annotations

import asyncio
import os
import shutil
import stat
import sys
from pathlib import Path

from ark_ai import __version__, paths
from ark_ai.config.settings import Settings
from ark_ai.ipc import launcher
from ark_ai import system_autostart as autostart
from ark_ai.media import capabilities
from ark_ai.memory.db import Database, DatabaseTooNew
from ark_ai.providers import ollama

OK, WARN, FAIL = "ok", "warn", "fail"


def _mode(p: Path) -> int:
    if os.name == "nt":  # Windows no usa permisos tipo 700: los da el perfil de usuario
        return 0o700 if p.is_dir() else 0o600
    return stat.S_IMODE(p.stat().st_mode)


async def run_doctor() -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    add = lambda st, name, detail="": out.append((st, name, detail))  # noqa: E731

    add(OK if sys.version_info >= (3, 11) else FAIL, "Python", sys.version.split()[0] + " (se necesita 3.11 o más)")
    add(OK, "Versión de ARK AI", __version__)

    for label, d in (("Carpeta de datos", paths.data_dir()), ("Carpeta de configuración", paths.config_dir())):
        if d.exists():
            ok = _mode(d) & 0o077 == 0
            add(OK if ok else WARN, label, f"{d} (permisos {oct(_mode(d))})" + ("" if ok else " → deberían ser 700"))
        else:
            add(OK, label, f"{d} (se creará al primer arranque)")

    for mod, label, fmt in (("docx", "python-docx", "Word"), ("pptx", "python-pptx", "PowerPoint"),
                            ("openpyxl", "openpyxl", "Excel"), ("reportlab", "reportlab", "PDF")):
        try:
            __import__(mod)
            add(OK, f"Documentos {fmt}", f"{label} instalado")
        except ImportError:
            add(WARN, f"Documentos {fmt}", f"falta {label}: pip install {label} (sin él no se crean archivos de ese formato)")

    dbp = paths.db_path()
    settings: dict = {}
    if dbp.exists():
        try:
            db = Database(dbp)
            ver, latest = db.schema_version(), db.latest_version()
            add(OK if ver == latest else WARN, "Base de datos", f"versión {ver} de {latest}")
            integ = db.integrity_check()
            add(OK if integ == "ok" else FAIL, "Integridad de la base de datos", integ)
            if ver == latest:
                settings = Settings(db).all()
            add(OK if _mode(dbp) & 0o077 == 0 else WARN, "Permisos de la base de datos", oct(_mode(dbp)))
            db.close()
        except DatabaseTooNew as e:
            add(FAIL, "Base de datos", str(e))
        except Exception as e:  # noqa: BLE001
            add(FAIL, "Base de datos", f"No se pudo abrir: {e}")
    else:
        add(OK, "Base de datos", "todavía no existe (primer arranque)")

    add(OK if launcher.daemon_alive() else WARN, "Cerebro (daemon)",
        "en ejecución" if launcher.daemon_alive() else "apagado (se inicia al abrir el chat o la figura)")

    try:
        import keyring
        from keyring.backends import fail
        kr = keyring.get_keyring()
        if isinstance(kr, fail.Keyring):
            add(WARN, "Llavero del sistema", "no disponible: se usará un archivo cifrado con contraseña maestra")
        else:
            add(OK, "Llavero del sistema", type(kr).__name__)
    except ImportError:
        add(WARN, "Llavero del sistema", "falta el paquete 'keyring': se usará un archivo cifrado")
    try:
        import cryptography  # noqa: F401
        add(OK, "cryptography", "instalado")
    except ImportError:
        add(WARN, "cryptography", "no instalado (solo hace falta si no hay llavero)")
    try:
        import PySide6
        add(OK, "PySide6 (ventanas)", PySide6.__version__)
    except ImportError:
        add(FAIL, "PySide6 (ventanas)", "no instalado: pip install PySide6")

    base = (settings.get("base_urls") or {}).get("ollama", "http://127.0.0.1:11434")
    det = await ollama.detect(base)
    if det["running"]:
        add(OK, "Ollama", f"activo, {len(det['models'])} modelo(s)")
    else:
        add(WARN, "Ollama", det["hint"])

    caps = capabilities.report(settings or {})
    for key, label in (("stt", "Voz a texto"), ("tts", "Texto a voz"), ("vision", "Imágenes"), ("video", "Video")):
        c = caps[key]
        add(OK if c["available"] else WARN, f"{label} (opcional)", "disponible" if c["available"] else c["reason"])

    st = autostart.status()
    add(OK, "Arranque automático", "activado" if st["enabled"] else "desactivado")
    return out


def format_report(rows: list[tuple[str, str, str]]) -> str:
    icon = {OK: "✔", WARN: "!", FAIL: "✘"}
    return "\n".join(f" {icon[s]}  {n}: {d}" if d else f" {icon[s]}  {n}" for s, n, d in rows)


def wipe_local_data() -> None:
    """Borra base de datos y claves (el cerebro debe estar apagado)."""
    if launcher.daemon_alive():
        raise RuntimeError("ARK AI está en ejecución. Ciérralo primero (ark-ai status / Apagar ARK AI).")
    try:
        from ark_ai.security.secrets import open_store
        store = open_store(paths.secrets_file())
        if store.backend == "llavero del sistema":
            store.wipe()
    except Exception:  # noqa: BLE001
        pass
    for p in paths.data_dir().glob("ark-ai.db*"):
        p.unlink(missing_ok=True)
    paths.secrets_file().unlink(missing_ok=True)
