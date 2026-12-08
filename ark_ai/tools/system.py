"""Control limitado del equipo: lista blanca de acciones, sin shell, siempre con confirmación."""
from __future__ import annotations

import asyncio
import shlex
import shutil
import subprocess
import webbrowser
from urllib.parse import urlsplit

from ark_ai.hostos import IS_WIN, detached_kwargs
from ark_ai.security.permissions import Level
from ark_ai.tools.base import Tool, ToolContext, ToolError, ToolResult


def _run(argv: list[str], timeout: float = 5.0) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, shell=False)


class OpenApp(Tool):
    name = "open_app"
    description = "Open an application from the user's allowed list (by its label)."
    parameters = {"type": "object", "properties": {"label": {"type": "string", "maxLength": 40}},
                  "required": ["label"]}
    level = Level.SYSTEM

    def summarize(self, args):
        return f"Abrir la aplicación «{args.get('label')}»"

    async def run(self, args, ctx):
        apps = ctx.settings()["allowed_apps"]
        cmd = apps.get(args["label"])
        if not cmd:
            known = ", ".join(apps) or "ninguna"
            raise ToolError(f"Esa aplicación no está en la lista permitida. Permitidas: {known}.")
        argv = [a.strip('"') for a in shlex.split(cmd, posix=False)] if IS_WIN else shlex.split(cmd)
        try:
            subprocess.Popen(argv, shell=False, **detached_kwargs(),
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            raise ToolError(f"No se pudo abrir: {e.strerror}") from e
        return ToolResult(f"Aplicación «{args['label']}» abierta.")


class OpenUrl(Tool):
    name = "open_url"
    description = "Open an http(s) link in the user's default browser."
    parameters = {"type": "object", "properties": {"url": {"type": "string", "maxLength": 2000}},
                  "required": ["url"]}
    level = Level.SYSTEM

    def summarize(self, args):
        return f"Abrir en el navegador: {args.get('url')}"

    async def run(self, args, ctx):
        u = urlsplit(args["url"])
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ToolError("Solo se pueden abrir enlaces http o https.")
        if IS_WIN:
            if not webbrowser.open(args["url"]):
                raise ToolError("No se pudo abrir el navegador.")
            return ToolResult("Enlace abierto en el navegador.")
        opener = shutil.which("xdg-open")
        if not opener:
            raise ToolError("No encuentro xdg-open en este equipo.")
        subprocess.Popen([opener, args["url"]], shell=False, start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return ToolResult("Enlace abierto en el navegador.")


class SetVolume(Tool):
    name = "set_volume"
    description = "Set the system output volume (0-100)."
    parameters = {"type": "object", "properties": {
        "percent": {"type": "integer", "minimum": 0, "maximum": 100}}, "required": ["percent"]}
    level = Level.SYSTEM

    def summarize(self, args):
        return f"Poner el volumen del sistema al {args.get('percent')} %"

    async def run(self, args, ctx):
        pct = int(args["percent"])
        if IS_WIN:
            raise ToolError("Cambiar el volumen del sistema todavía no está disponible en Windows.")
        if shutil.which("wpctl"):
            argv = ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{pct / 100:.2f}"]
        elif shutil.which("pactl"):
            argv = ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{pct}%"]
        else:
            raise ToolError("No encuentro wpctl ni pactl para controlar el volumen.")
        res = await asyncio.to_thread(_run, argv)
        if res.returncode != 0:
            raise ToolError("No se pudo cambiar el volumen.")
        return ToolResult(f"Volumen al {pct} %.")
