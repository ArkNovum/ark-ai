"""Arranque automático en Linux (sin root).

- Si hay systemd de usuario: servicio `ark-ai.service` para el cerebro (daemon).
- Siempre: entrada XDG autostart para la figura (`ark-ai orb`), que además arranca el cerebro
  si todavía no está vivo. Así funciona en distros sin systemd.
Todo lo específico de Linux está aquí, aislado del resto del programa.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from ark_ai import paths
from ark_ai.hostos import self_command

SERVICE_NAME = "ark-ai.service"


def service_path() -> Path:
    return paths.xdg_config_home() / "systemd" / "user" / SERVICE_NAME


def orb_entry_path() -> Path:
    return paths.xdg_config_home() / "autostart" / "ark-ai-orb.desktop"


def menu_entry_path() -> Path:
    return paths.xdg_data_home() / "applications" / "ark-ai.desktop"


def systemd_available() -> bool:
    exe = shutil.which("systemctl")
    if not exe:
        return False
    try:
        return subprocess.run([exe, "--user", "show-environment"], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _command(*extra: str) -> list[str]:
    return self_command(*extra)


def _systemd_quote(arg: str) -> str:
    return '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def _desktop_quote(arg: str) -> str:
    if not re.search(r"[\s\"'\\<>~|&;$*?#()`]", arg):
        return arg
    esc = arg.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    return f'"{esc}"'


def service_text() -> str:
    cmd = " ".join(_systemd_quote(a) for a in _command("daemon"))
    return (
        "[Unit]\nDescription=ARK AI (cerebro del asistente)\n\n"
        f"[Service]\nType=simple\nExecStart={cmd}\nRestart=on-failure\nRestartSec=5\n"
        "NoNewPrivileges=yes\n\n[Install]\nWantedBy=default.target\n"
    )


def desktop_text(name: str, *args: str, hidden: bool) -> str:
    cmd = " ".join(_desktop_quote(a) for a in _command(*args))
    lines = ["[Desktop Entry]", "Type=Application", f"Name={name}", f"Exec={cmd}", "Terminal=false"]
    if hidden:
        lines += ["X-GNOME-Autostart-enabled=true", "NoDisplay=true"]
    else:
        lines += ["Categories=Utility;", "Comment=Asistente de IA personal"]
    return "\n".join(lines) + "\n"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o644)


def _ctl(*args: str) -> bool:
    try:
        return subprocess.run(["systemctl", "--user", *args], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def enable(use_systemctl: bool = True) -> dict:
    """Activa el arranque automático. Solo se llama con el consentimiento del usuario."""
    result = {"systemd": False, "orb_entry": False}
    _write(orb_entry_path(), desktop_text("ARK AI (asistente)", "orb", hidden=True))
    result["orb_entry"] = True
    if use_systemctl and systemd_available():
        _write(service_path(), service_text())
        if _ctl("daemon-reload") and _ctl("enable", SERVICE_NAME):
            result["systemd"] = True
            _ctl("start", SERVICE_NAME)  # si ya estaba corriendo, el segundo intento sale solo y en silencio
    return result


def disable(use_systemctl: bool = True) -> dict:
    if use_systemctl and service_path().exists():
        if systemd_available():
            _ctl("disable", "--now", SERVICE_NAME)
        service_path().unlink(missing_ok=True)
        if systemd_available():
            _ctl("daemon-reload")
    orb_entry_path().unlink(missing_ok=True)
    return status()


def install_menu_entry() -> Path:
    p = menu_entry_path()
    _write(p, desktop_text("ARK AI", "orb", hidden=False))
    return p


def status() -> dict:
    return {
        "systemd_available": systemd_available(),
        "service_file": service_path().exists(),
        "orb_entry": orb_entry_path().exists(),
        "enabled": orb_entry_path().exists(),
    }
