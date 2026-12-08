"""Arranque automático en Windows (sin administrador): clave «Run» del usuario en el registro."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from ark_ai.hostos import FROZEN

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "ARK AI"


def _gui_executable() -> str:
    """Programa sin ventana de consola: el .exe «ark-ai-gui» instalado, o pythonw.exe desde el código fuente."""
    if FROZEN:
        gui = Path(sys.executable).with_name("ark-ai-gui.exe")
        return str(gui if gui.exists() else sys.executable)
    pyw = Path(sys.executable).with_name("pythonw.exe")
    return str(pyw if pyw.exists() else sys.executable)


def _command() -> str:
    args = ["orb"] if FROZEN else ["-m", "ark_ai", "orb"]
    return subprocess.list2cmdline([_gui_executable(), *args])


def _is_on() -> bool:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, VALUE_NAME)
            return True
    except OSError:
        return False


def enable(use_systemctl: bool = True) -> dict:
    """Activa el arranque automático. Solo se llama con el consentimiento del usuario."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, _command())
    return status()


def disable(use_systemctl: bool = True) -> dict:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, VALUE_NAME)
    except OSError:
        pass
    return status()


def install_menu_entry() -> Path:
    """El acceso del menú Inicio lo crea el instalador; aquí no hay nada más que hacer."""
    return Path(_gui_executable())


def status() -> dict:
    on = _is_on()
    return {"systemd_available": False, "service_file": False, "orb_entry": on, "enabled": on}
