"""Comandos de terminal de ARK AI."""
from __future__ import annotations

import argparse
import asyncio
import sys

from ark_ai import APP_NAME, __version__, paths


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ark-ai", description=f"{APP_NAME}: asistente de IA personal de escritorio")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("chat", help="abre la ventana de chat (por defecto)")
    sub.add_parser("orb", help="abre la figura flotante (modo asistente)")
    sub.add_parser("daemon", help="inicia el cerebro en primer plano")
    sub.add_parser("status", help="muestra el estado del cerebro")
    say = sub.add_parser("say", help="habla con el asistente desde la terminal")
    say.add_argument("text", nargs="+")
    sub.add_parser("models", help="lista los modelos de Ollama instalados")
    sub.add_parser("doctor", help="revisa la instalación")
    sub.add_parser("stop", help="apaga el cerebro")
    sub.add_parser("reset", help="borra TODOS los datos (con confirmación)")
    sub.add_parser("privacy", help="muestra qué datos guarda ARK AI, dónde y a quién se envían")
    exp = sub.add_parser("export", help="exporta tus datos (conversaciones, memorias, auditoría) a un JSON privado")
    exp.add_argument("destino", nargs="?", help="archivo de salida (por defecto, la carpeta actual)")
    auto = sub.add_parser("autostart", help="arranque automático")
    auto.add_argument("action", choices=["on", "off", "status"])
    sub.add_parser("unlock", help="desbloquea el almacén de claves (modo archivo cifrado)")
    sub.add_parser("desktop-entry", help="añade ARK AI al menú de aplicaciones")
    sub.add_parser("version", help="muestra la versión")
    setup = sub.add_parser("setup", help="(Windows) descarga Ollama, el modelo de IA y el micrófono; se puede repetir")
    setup.add_argument("--model", default=None, help="modelo de IA (por defecto qwen3.5:4b)")
    setup.add_argument("--whisper", default="base", help="modelo del micrófono: tiny | base | small | medium")
    setup.add_argument("--pause-on-error", action="store_true", help="espera una tecla si algo falla (para el instalador)")
    return p


def _run_module(argv: list[str]) -> int:
    """Uso interno: ejecuta «python -m <módulo>» desde el programa empaquetado (que no trae un intérprete aparte)."""
    import runpy

    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # Windows usa otra codificación por defecto: se pierden las tildes
        except (AttributeError, OSError):
            pass
    sys.argv = [argv[0], *argv[1:]]
    runpy.run_module(argv[0], run_name="__main__", alter_sys=True)
    return 0


def _safe_console() -> None:
    """La consola de Windows usa una codificación que no puede mostrar ✔ ni ✘: se sustituyen en vez de fallar."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, OSError, ValueError):  # sin consola (programa sin ventana) o ya cerrada
            pass


def main(argv: list[str] | None = None) -> int:
    if sys.platform == "win32":
        _safe_console()
    raw = sys.argv[1:] if argv is None else argv
    if raw and raw[0] == "_run-module" and len(raw) > 1:
        return _run_module(raw[1:])
    args = build_parser().parse_args(argv)
    cmd = args.cmd or "chat"
    if cmd == "version":
        print(f"{APP_NAME} {__version__}")
        return 0
    if cmd == "daemon":
        return _daemon()
    if cmd in ("chat", "orb"):
        try:
            from ark_ai.ui import app
        except ImportError as e:
            print(f"Falta PySide6 para abrir ventanas ({e}).\nInstálalo con: pip install PySide6", file=sys.stderr)
            return 1
        return app.run_chat() if cmd == "chat" else app.run_orb()
    if cmd == "doctor":
        from ark_ai.core import maintenance
        print(maintenance.format_report(asyncio.run(maintenance.run_doctor())))
        return 0
    if cmd == "models":
        return asyncio.run(_models())
    if cmd == "autostart":
        return _autostart(args.action)
    if cmd == "reset":
        return _reset()
    if cmd in ("privacy", "export"):
        return _privacy(cmd, getattr(args, "destino", None))
    if cmd == "desktop-entry":
        from ark_ai import system_autostart as autostart
        print(f"Entrada de menú creada: {autostart.install_menu_entry()}")
        return 0
    if cmd == "setup":
        from ark_ai.windows import setup_win
        return setup_win.run(model=args.model, whisper=args.whisper, pause_on_error=args.pause_on_error)
    if cmd == "unlock":
        return asyncio.run(_unlock())
    if cmd == "status":
        return asyncio.run(_status())
    if cmd == "stop":
        return asyncio.run(_stop())
    if cmd == "say":
        return asyncio.run(_say(" ".join(args.text)))
    return 1


def _daemon() -> int:
    from ark_ai import logs
    from ark_ai.core.daemon import Daemon
    from ark_ai.ipc.server import AlreadyRunning

    logs.setup(to_file=True)
    try:
        asyncio.run(_run_daemon(Daemon))
    except AlreadyRunning:
        return 0  # ya hay uno vivo: salida limpia para que systemd no lo reintente
    return 0


async def _run_daemon(cls) -> None:
    d = cls()
    await d.run_forever()


async def _connect():
    from ark_ai.ipc import launcher
    from ark_ai.ipc.client import AsyncClient, ClientError

    if not await asyncio.to_thread(launcher.ensure_daemon):
        raise ClientError("No pude iniciar el cerebro de ARK AI. Prueba 'ark-ai doctor'.")
    return AsyncClient


async def _status() -> int:
    from ark_ai.ipc import launcher
    from ark_ai.ipc.client import AsyncClient

    if not launcher.daemon_alive():
        print("ARK AI está apagado.")
        return 0
    c = AsyncClient(paths.socket_path())
    await c.connect()
    st = await c.call("get_state")
    await c.close()
    print(f"ARK AI {st['version']} en marcha")
    print(f"  Asistente : {st['assistant_name'] or '(sin configurar)'}")
    print(f"  Cerebro   : {st['provider_label'] or '-'} {st['model']}")
    print(f"  Claves    : {st['secrets']['backend']}" + (" (BLOQUEADO)" if st["secrets"]["locked"] else ""))
    u = st["usage"]
    print(f"  Tokens    : sesión {u['session_total']}, hoy {u['today_total']}")
    return 0


async def _unlock() -> int:
    import getpass

    from ark_ai.ipc.client import AsyncClient, ClientError

    try:
        AsyncClientCls = await _connect()
        c = AsyncClientCls(paths.socket_path())
        await c.connect()
        st = await c.call("get_state")
        if not st["secrets"]["locked"]:
            print(f"Las claves ya están disponibles ({st['secrets']['backend']}).")
        else:
            await c.call("unlock_secrets", passphrase=getpass.getpass("Contraseña maestra: "))
            print("Claves desbloqueadas.")
        await c.close()
    except ClientError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


async def _stop() -> int:
    from ark_ai.ipc import launcher
    from ark_ai.ipc.client import AsyncClient

    if not launcher.daemon_alive():
        print("ARK AI ya estaba apagado.")
        return 0
    c = AsyncClient(paths.socket_path())
    await c.connect()
    await c.call("shutdown")
    await c.close()
    print("ARK AI se está apagando.")
    return 0


async def _models() -> int:
    from ark_ai.providers import ollama

    det = await ollama.detect()
    if not det["running"]:
        print(det["hint"])
        return 1
    if det["vram_mb"]:
        print(f"GPU NVIDIA detectada: {det['vram_mb']} MB de VRAM")
    for m in det["models"]:
        vis = " [visión]" if m["vision"] else ""
        print(f"- {m['name']}  ({m['size_bytes'] / 1e9:.1f} GB){vis}  {m['fit']}")
    if det["hint"]:
        print(det["hint"])
    return 0


def _autostart(action: str) -> int:
    from ark_ai import system_autostart as autostart

    if action == "on":
        print(autostart.enable())
    elif action == "off":
        print(autostart.disable())
    else:
        print(autostart.status())
    return 0


def _privacy(cmd: str, dest: str | None) -> int:
    from pathlib import Path
    from datetime import datetime
    from ark_ai.memory import privacy
    from ark_ai.memory.db import Database

    if not paths.db_path().exists():
        print("Todavía no hay datos guardados.")
        return 0
    db = Database(paths.db_path())
    try:
        if cmd == "export":
            out = Path(dest) if dest else Path.cwd() / f"ark-ai-mis-datos-{datetime.now():%Y%m%d-%H%M%S}.json"
            try:
                print(f"Exportado a: {privacy.export_all(db, out)} (solo tú puedes leerlo; no incluye claves de API)")
            except OSError as e:
                print(f"No se pudo exportar: {e.strerror}", file=sys.stderr)
                return 1
            return 0
        info = privacy.summary(db)
        print(f"""{APP_NAME}: privacidad

Guardado SOLO en tu equipo:
  - {info['conversations']} conversaciones ({info['messages']} mensajes), {info['memories']} recuerdos, {info['audit_entries']} registros de auditoría
  - Datos:  {info['data_folder']}
  - Ajustes: {info['config_folder']}
  - Las claves de API van al llavero del sistema (o a un archivo cifrado), nunca en texto plano.

Se envía fuera de tu equipo únicamente:
  - Lo que escribes y el contenido de los archivos/páginas que el asistente lee, al proveedor de IA que elegiste
    (si es Ollama, no sale nada de tu equipo).
  - Búsquedas web y páginas que pidas abrir.
  ARK AI no envía telemetría ni estadísticas de uso.

Controles:  ark-ai export  (descargar tus datos) · ark-ai reset  (borrarlo todo)
            Ajustes > Privacidad: retención automática, confirmación antes de enviar archivos a la nube.""")
    finally:
        db.close()
    return 0


def _reset() -> int:
    from ark_ai.core import maintenance

    print("Esto borra TODOS tus datos de ARK AI: personalidad, historial, memoria, ajustes y claves.")
    if input("Escribe BORRAR para continuar: ").strip() != "BORRAR":
        print("Cancelado.")
        return 1
    try:
        maintenance.wipe_local_data()
    except RuntimeError as e:
        print(e)
        return 1
    print("Datos borrados. La próxima vez empezarás desde el asistente de bienvenida.")
    return 0


async def _say(text: str) -> int:
    from ark_ai.ipc.client import AsyncClient, ClientError

    done = asyncio.Event()
    loop = asyncio.get_running_loop()
    client_ref: dict = {}

    async def answer(req: dict) -> None:
        print(f"\n[{req['level']}] {req['summary']}")
        if req.get("details"):
            print(req["details"][:600])
        if req.get("warning"):
            print(f"AVISO: {req['warning']}")
        ans = await loop.run_in_executor(None, input, "¿Permitir? (s/N): ")
        await client_ref["c"].call("confirm_response", request_id=req["id"], allow=ans.strip().lower() in ("s", "si", "sí", "y"))

    def on_event(name: str, data: dict) -> None:
        if name == "token":
            print(data["text"], end="", flush=True)
        elif name == "tool_start":
            print(f"\n[herramienta] {data['summary']}", flush=True)
        elif name == "confirm_request":
            asyncio.create_task(answer(data))
        elif name in ("message_done", "turn_cancelled"):
            print()
            done.set()
        elif name == "turn_error":
            print(f"\nError: {data['message']}", file=sys.stderr)
            done.set()

    try:
        AsyncClientCls = await _connect()
        c = AsyncClientCls(paths.socket_path(), on_event)
        client_ref["c"] = c
        await c.connect()
        await c.call("hello", env={})
        await c.call("chat", text=text)
        await asyncio.wait_for(done.wait(), 600)
        await c.close()
    except ClientError as e:
        print(e, file=sys.stderr)
        return 1
    return 0
