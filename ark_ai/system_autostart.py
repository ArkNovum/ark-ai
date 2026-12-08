"""Arranque automático y entrada de menú: se elige la implementación según el sistema."""
from __future__ import annotations

from ark_ai.hostos import IS_WIN

if IS_WIN:
    from ark_ai.windows.autostart import disable, enable, install_menu_entry, status
else:
    from ark_ai.linux.autostart import disable, enable, install_menu_entry, status

__all__ = ["disable", "enable", "install_menu_entry", "status"]
