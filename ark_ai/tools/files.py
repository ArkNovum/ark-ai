"""Herramientas de archivos: solo dentro de las carpetas que el usuario autorizó.

Dónde se guarda un archivo nuevo (siempre se le muestra al usuario ANTES de confirmar):
  1. la ruta absoluta que indique el usuario (si está dentro de una carpeta autorizada);
  2. «Escritorio/…», «Documentos/…», «Descargas/…» -> esas carpetas reales del usuario;
  3. un nombre suelto («informe.docx») -> la carpeta de guardado elegida en Ajustes.
Además, en el cuadro de confirmación el usuario puede pulsar «Cambiar ubicación…».
"""
from __future__ import annotations

import asyncio
import os
import stat
import tempfile
from pathlib import Path

from ark_ai.config.settings import effective_save_folder
from ark_ai.security.pathguard import PathDenied, check_write_target, resolve_allowed
from ark_ai.security.permissions import Level
from ark_ai.tools import documents
from ark_ai.tools.base import Tool, ToolContext, ToolError, ToolResult
from ark_ai.hostos import O_BINARY, O_NOFOLLOW

MAX_READ = 200_000
MAX_WRITE = 200_000


def _roots(ctx: ToolContext) -> list[str]:
    return ctx.settings()["allowed_folders"]


def resolve_path(ctx: ToolContext, raw: str, must_exist: bool = False, writing: bool = False) -> Path:
    s = ctx.settings()
    try:
        p = resolve_allowed(raw, _roots(ctx), ctx.forbidden, must_exist=must_exist, base=effective_save_folder(s))
        if writing:
            check_write_target(p)
        return p
    except PathDenied as e:
        raise ToolError(str(e)) from e


_resolve = resolve_path  # compatibilidad con otros módulos


def atomic_write(path: Path, data: bytes, *, append: bool = False, mode: int = 0o644) -> None:
    """Escribe sin dejar archivos a medias: primero a un temporal en la misma carpeta y luego se renombra."""
    if append and path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | (O_NOFOLLOW | O_BINARY))
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        return
    fd, tmp = tempfile.mkstemp(prefix=".ark-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, mode & ~_umask())
        os.replace(tmp, path)  # si path era un enlace simbólico, se reemplaza el enlace, no su destino
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _umask() -> int:
    cur = os.umask(0)
    os.umask(cur)
    return cur


class ListDir(Tool):
    name = "list_dir"
    description = "List the files and folders inside an allowed folder."
    parameters = {"type": "object", "properties": {"path": {"type": "string", "maxLength": 1000}},
                  "required": ["path"]}
    sends_content = True

    async def run(self, args, ctx):
        p = resolve_path(ctx, args["path"], must_exist=True)
        if not p.is_dir():
            raise ToolError("Eso no es una carpeta.")
        lines = []
        for i, entry in enumerate(sorted(os.scandir(p), key=lambda e: e.name.lower())):
            if i >= 200:
                lines.append("... (hay más entradas)")
                break
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            kind = "carpeta" if stat.S_ISDIR(st.st_mode) else "archivo"
            lines.append(f"{kind}\t{st.st_size}\t{entry.name}")
        return ToolResult("\n".join(lines) or "(carpeta vacía)", untrusted=True, source=str(p))


class ReadFile(Tool):
    name = "read_file"
    description = "Read a text file inside an allowed folder (max 200 KB)."
    parameters = {"type": "object", "properties": {"path": {"type": "string", "maxLength": 1000}},
                  "required": ["path"]}
    sends_content = True

    def summarize(self, args):
        return f"Leer {args.get('path')}"

    async def run(self, args, ctx):
        p = resolve_path(ctx, args["path"], must_exist=True)
        if not p.is_file():
            raise ToolError("Eso no es un archivo.")

        def _read() -> bytes:
            fd = os.open(p, os.O_RDONLY | (O_NOFOLLOW | O_BINARY))  # no sigue enlaces simbólicos
            with os.fdopen(fd, "rb") as fh:
                return fh.read(MAX_READ + 1)

        try:
            raw = await asyncio.to_thread(_read)
        except OSError as e:
            raise ToolError(f"No se pudo leer: {e.strerror}") from e
        if b"\x00" in raw[:4096]:
            raise ToolError("Parece un archivo binario; solo leo texto.")
        note = "\n[... recortado a 200 KB ...]" if len(raw) > MAX_READ else ""
        return ToolResult(raw[:MAX_READ].decode("utf-8", "replace") + note, untrusted=True, source=str(p))


class WriteFile(Tool):
    name = "write_file"
    description = (
        "Create or modify a file inside an allowed folder; the user must confirm and sees the exact destination. "
        "FORMAT = the file extension: .docx (Word), .pdf, .pptx (PowerPoint), .xlsx (Excel), .odt, .md, .txt, .csv, "
        ".json, .html. Never use .ppt/.doc/.xls. For docx/pdf/pptx/xlsx write the content in simple Markdown: "
        "'# Title', '## Section', '- bullets', '1. numbered', '| a | b |' tables, **bold**. In pptx every '## Heading' "
        "is a new slide; in xlsx use CSV or a Markdown table ('## Name' starts a new sheet). "
        "PATH: use the exact folder the user named (absolute path, or 'Desktop/…', 'Documents/…', 'Downloads/…'); "
        "if they named none, pass only the file name and it is saved in their default save folder. "
        "mode: create (fails if it exists), overwrite, or append."
    )
    parameters = {"type": "object", "properties": {
        "path": {"type": "string", "maxLength": 1000},
        "content": {"type": "string", "maxLength": MAX_WRITE},
        "mode": {"type": "string", "enum": ["create", "overwrite", "append"]},
    }, "required": ["path", "content"]}
    level = Level.WRITE
    file_arg = "path"

    def summarize(self, args):
        return f"Escribir {len(args.get('content', ''))} caracteres en {args.get('path')} ({args.get('mode', 'create')})"

    def describe(self, args, info):
        where = info.get("path") or args.get("path")
        verb = {"overwrite": "Reemplazar", "append": "Añadir a"}.get(args.get("mode", "create"), "Crear")
        return f"{verb} {Path(where).name} en {Path(where).parent}"

    def details(self, args):
        return args.get("content", "")[:1500]

    def prepare(self, args, ctx):
        mode = args.get("mode", "create")
        p = resolve_path(ctx, args["path"], writing=True)
        if p.is_dir():
            raise ToolError("Esa ruta es una carpeta.")
        try:
            documents.check_extension(p)
        except ValueError as e:
            raise ToolError(str(e)) from e
        if p.suffix.lower() in (".pdf", ".docx", ".odt", ".pptx", ".xlsx") and mode == "append":
            raise ToolError("Para añadir contenido a un documento, envía el texto completo y crea una nueva versión.")
        exists = p.exists()
        if mode == "create" and exists:
            raise ToolError(f"Ya existe {p}. Pregunta al usuario si quiere reemplazarlo (mode=overwrite) "
                            "o guardarlo con otro nombre.")
        try:  # falla ahora (p. ej. falta una biblioteca) y no después de que el usuario aceptó
            documents.render(p, args["content"])
        except ValueError as e:
            raise ToolError(str(e)) from e
        # Carpetas intermedias que faltan: se crean solo si siguen dentro de lo autorizado (ya validado arriba).
        missing = not p.parent.is_dir()
        return {"path": str(p), "folder": str(p.parent), "name": p.name, "overwrite": exists and mode == "overwrite",
                "append": exists and mode == "append", "creates_folder": missing, "can_change_path": True,
                "kind": p.suffix.lower().lstrip(".")}

    async def run(self, args, ctx):
        mode = args.get("mode", "create")
        p = resolve_path(ctx, args["path"], writing=True)
        if p.is_dir():
            raise ToolError("Esa ruta es una carpeta.")
        if mode == "create" and p.exists():
            raise ToolError("El archivo ya existe.")
        try:
            data = documents.render(p, args["content"])
        except ValueError as e:
            raise ToolError(str(e)) from e
        try:
            await asyncio.to_thread(self._write, p, data, mode)
        except OSError as e:
            raise ToolError(f"No se pudo escribir: {e.strerror}") from e
        return ToolResult(f"Archivo guardado en: {p} ({len(data)} bytes). Dile al usuario esta ruta exacta.",
                          created_path=str(p))

    @staticmethod
    def _write(p: Path, data: bytes, mode: str) -> None:
        p.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(p, data, append=(mode == "append"))
