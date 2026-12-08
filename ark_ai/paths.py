"""Rutas del programa (estándar XDG) y creación de carpetas privadas.

Para pruebas se puede definir la variable ARK_AI_HOME: todo queda dentro de esa
carpeta y NUNCA se toca el directorio real del usuario.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path

APP_DIR = "ark-ai"


def _override() -> Path | None:
    value = os.environ.get("ARK_AI_HOME")
    return Path(value) if value else None


def _win_dir(var: str, fallback: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / fallback)


def xdg_config_home() -> Path:
    o = _override()
    if o:
        return o / "xdg-config"
    if os.name == "nt":
        return _win_dir("APPDATA", "AppData/Roaming")
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def xdg_data_home() -> Path:
    o = _override()
    if o:
        return o / "xdg-data"
    if os.name == "nt":
        return _win_dir("LOCALAPPDATA", "AppData/Local")
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def config_dir() -> Path:
    o = _override()
    return o / "config" if o else xdg_config_home() / APP_DIR


def data_dir() -> Path:
    o = _override()
    if o:
        return o / "data"
    if os.name == "nt":
        return xdg_data_home() / APP_DIR
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / APP_DIR


def runtime_dir() -> Path:
    o = _override()
    if o:
        return o / "run"
    if os.name == "nt":  # la carpeta del perfil de usuario ya es privada de ese usuario
        return xdg_data_home() / APP_DIR / "run"
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg:
        return Path(xdg) / APP_DIR
    return Path(f"/tmp/ark-ai-{os.getuid()}")


def socket_path() -> Path:
    return runtime_dir() / "ipc.sock"


def db_path() -> Path:
    return data_dir() / "ark-ai.db"


def secrets_file() -> Path:
    return data_dir() / "secrets.enc"


def ensure_private_dir(path: Path) -> Path:
    """Crea la carpeta con permisos 700 y comprueba que es tuya (no un enlace)."""
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    st = path.lstat()
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise PermissionError(f"{path} no es una carpeta normal")
    if os.name == "nt":  # Windows no tiene UID ni modo 700: lo cubren los permisos del perfil de usuario
        return path
    if st.st_uid != os.getuid():
        raise PermissionError(f"{path} pertenece a otro usuario")
    if stat.S_IMODE(st.st_mode) != 0o700:
        path.chmod(0o700)
    return path


def protected_dirs() -> list[Path]:
    """Carpetas propias que las herramientas de archivos nunca pueden tocar."""
    return [config_dir(), data_dir(), runtime_dir()]
