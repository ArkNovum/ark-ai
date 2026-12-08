"""Herramientas locales de creación y análisis de multimedia."""
from __future__ import annotations

import asyncio
import os
import re
import xml.etree.ElementTree as ET

import base64
from pathlib import Path

from ark_ai.config.settings import effective_save_folder
from ark_ai.security.pathguard import PathDenied, check_write_target, resolve_allowed
from ark_ai.security.permissions import Level
from ark_ai.tools.base import Tool, ToolContext, ToolError, ToolResult
from ark_ai.hostos import O_BINARY, O_NOFOLLOW


def _resolve(ctx: ToolContext, raw: str):
    try:
        return resolve_allowed(raw, ctx.settings()["allowed_folders"], ctx.forbidden, must_exist=True)
    except PathDenied as e:
        raise ToolError(str(e)) from e


def _resolve_new(ctx: ToolContext, raw: str, suffixes: tuple[str, ...], what: str) -> Path:
    """Ruta de un archivo NUEVO: misma lógica de carpeta que write_file (la elegida por el usuario)."""
    s = ctx.settings()
    try:
        target = resolve_allowed(raw, s["allowed_folders"], ctx.forbidden, base=effective_save_folder(s))
        check_write_target(target)
    except PathDenied as e:
        raise ToolError(str(e)) from e
    if target.suffix.lower() not in suffixes or target.is_dir():
        raise ToolError(f"{what} debe guardarse como {' o '.join(suffixes)} dentro de una carpeta autorizada.")
    if target.exists():
        raise ToolError("Ese archivo ya existe; elige otro nombre para no sobrescribirlo.")
    return target


class AnalyzeImage(Tool):
    name = "analyze_image"
    description = "Describe an image file (inside an allowed folder) using the local vision model."
    parameters = {"type": "object", "properties": {
        "path": {"type": "string", "maxLength": 1000},
        "question": {"type": "string", "maxLength": 500}}, "required": ["path"]}

    async def run(self, args, ctx):
        if ctx.describe_image is None:
            raise ToolError("El análisis de imágenes no está configurado (elige un modelo con visión en Ajustes).")
        p = _resolve(ctx, args["path"])
        text = await ctx.describe_image(p, args.get("question") or "Describe this image in detail.")
        return ToolResult(text, untrusted=True, source=str(p))


class AnalyzeVideo(Tool):
    name = "analyze_video"
    description = "Summarize a video file (inside an allowed folder) by analyzing a few frames locally."
    parameters = {"type": "object", "properties": {
        "path": {"type": "string", "maxLength": 1000},
        "frames": {"type": "integer", "minimum": 1, "maximum": 8}}, "required": ["path"]}

    async def run(self, args, ctx):
        if ctx.describe_video is None:
            raise ToolError("El análisis de video no está configurado (elige un modelo con visión y instala ffmpeg).")
        p = _resolve(ctx, args["path"])
        text = await ctx.describe_video(p, int(args.get("frames", 4)))
        return ToolResult(text, untrusted=True, source=str(p))


_SVG_TAGS = {"svg", "g", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text", "tspan",
             "defs", "linearGradient", "radialGradient", "stop", "clipPath", "title", "desc", "mask", "pattern",
             "filter", "feGaussianBlur", "feOffset", "feMerge", "feMergeNode", "feFlood", "feComposite",
             "feDropShadow", "use", "symbol"}
_SVG_ATTRS = {"xmlns", "viewBox", "width", "height", "x", "y", "x1", "x2", "y1", "y2", "cx", "cy", "r", "rx", "ry",
              "d", "points", "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-linecap",
              "stroke-linejoin", "stroke-dasharray", "stroke-opacity", "opacity", "transform", "id", "offset",
              "stop-color", "stop-opacity", "gradientUnits", "gradientTransform", "clip-path", "font-size",
              "font-family", "font-weight", "font-style", "text-anchor", "dominant-baseline", "letter-spacing",
              "preserveAspectRatio", "fx", "fy", "spreadMethod", "mask", "filter", "stdDeviation", "in", "in2",
              "result", "dx", "dy", "flood-color", "flood-opacity", "operator", "patternUnits", "patternTransform",
              "filterUnits", "maskUnits", "clipPathUnits", "href", "fill-rule", "clip-rule", "stroke-miterlimit",
              "stroke-dashoffset", "text-decoration", "mix-blend-mode"}
_SHAPES = {"rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text"}


def validate_svg(svg: str) -> tuple[bytes, int]:
    """Valida y normaliza un SVG. Devuelve (bytes, cantidad_de_formas). Lanza ToolError con un mensaje útil."""
    if len(svg) > 120_000:
        raise ToolError("La imagen supera el tamaño permitido.")
    if "<!doctype" in svg.lower() or "<!entity" in svg.lower():
        raise ToolError("El SVG no puede incluir declaraciones externas de XML.")
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as e:
        raise ToolError(f"El contenido no es un SVG válido ({e}). Revisa que todas las etiquetas estén cerradas.") from e
    if root.tag.rsplit("}", 1)[-1].lower() != "svg":
        raise ToolError("El documento debe tener un elemento raíz SVG.")
    if root.tag == "svg":
        root.set("xmlns", "http://www.w3.org/2000/svg")
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    shapes = 0
    for element in root.iter():
        name = element.tag.rsplit("}", 1)[-1]
        if name not in _SVG_TAGS:
            raise ToolError(f"El SVG incluye un elemento no permitido: <{name}>. Usa solo formas, degradados y filtros "
                            "(nada de <image>, <style>, <script> ni <foreignObject>).")
        shapes += name in _SHAPES
        for attr, value in element.attrib.items():
            attr_name = attr.rsplit("}", 1)[-1]
            if attr_name.lower().startswith("on") or attr_name not in _SVG_ATTRS:
                raise ToolError(f"El SVG incluye un atributo no permitido: {attr_name}.")
            if attr_name == "href" and not value.startswith("#"):
                raise ToolError("El SVG no puede cargar recursos externos (los enlaces deben empezar por #).")
            if re.search(r"url\(\s*['\"]?(?!#)[^)]", value, re.I) or "javascript:" in value.lower():
                raise ToolError("El SVG no puede cargar recursos externos ni código activo.")
    if "viewBox" not in root.attrib:
        w, h = root.get("width", "1024"), root.get("height", "1024")
        if re.fullmatch(r"\d+(\.\d+)?(px)?", w) and re.fullmatch(r"\d+(\.\d+)?(px)?", h):
            root.set("viewBox", f"0 0 {w.replace('px', '')} {h.replace('px', '')}")
        else:
            root.set("viewBox", "0 0 1024 1024")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True), shapes


class CreateVectorImage(Tool):
    name = "create_vector_image"
    description = (
        "Draw an ORIGINAL vector illustration (icon, logo, diagram, poster, simple scene) as an SVG file. "
        "Use this for flat/graphic art; for realistic pictures or photos use generate_image if available. "
        "RULES FOR A FAITHFUL RESULT: (1) 'subject' = the user's request restated in one sentence, including EVERY "
        "element, colour, text and style they mentioned. (2) Draw every element of the subject and nothing unrelated. "
        "(3) Use viewBox=\"0 0 1024 1024\" (or another size that fits the subject), a background rect, and build "
        "complex objects from several shapes with gradients. (4) Allowed: shapes, paths, text, gradients, filters, "
        "<use href=\"#id\">. Forbidden: <image>, <style>, <script>, external links. "
        "The user sees a PREVIEW and confirms before it is saved."
    )
    parameters = {"type": "object", "properties": {
        "subject": {"type": "string", "maxLength": 500,
                    "description": "What the user asked for, in one sentence, with all their details."},
        "path": {"type": "string", "maxLength": 1000, "description": "File name or path ending in .svg"},
        "svg": {"type": "string", "maxLength": 120000}}, "required": ["subject", "path", "svg"]}
    level = Level.WRITE
    file_arg = "path"

    def summarize(self, args):
        return f"Crear ilustración SVG: {str(args.get('subject', ''))[:120]}"

    def describe(self, args, info):
        where = info.get("path") or args.get("path")
        return f"Guardar la ilustración «{str(args.get('subject', ''))[:100]}» como {Path(where).name} en {Path(where).parent}"

    def details(self, args):
        return "Lo que se pidió: " + str(args.get("subject", ""))[:500]

    def prepare(self, args, ctx):
        target = _resolve_new(ctx, args["path"], (".svg",), "La imagen")
        data, shapes = validate_svg(args["svg"])
        if shapes < 3:
            raise ToolError("El dibujo es demasiado simple (menos de 3 formas). Dibuja todos los elementos que pidió "
                            "el usuario con formas, degradados y detalles, y vuelve a intentarlo.")
        return {"path": str(target), "folder": str(target.parent), "name": target.name, "can_change_path": True,
                "kind": "svg", "preview": {"kind": "svg", "data": data.decode("utf-8")}}

    async def run(self, args, ctx):
        target = _resolve_new(ctx, args["path"], (".svg",), "La imagen")
        data, _ = validate_svg(args["svg"])
        data = data.replace(b"<svg ", b"<svg ", 1)
        root_text = data.decode("utf-8")
        subject = str(args.get("subject", "")).strip()
        if subject and "<desc" not in root_text:  # accesibilidad: describe la imagen para lectores de pantalla
            esc = subject.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            root_text = re.sub(r"(<svg\b[^>]*>)", lambda m: m.group(1) + f"<desc>{esc}</desc>", root_text, count=1)
            data = root_text.encode("utf-8")

        def write_new() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | (O_NOFOLLOW | O_BINARY), 0o644)
            identity = os.fstat(fd)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
            except OSError:
                try:
                    current = target.lstat()
                    if (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
                        target.unlink()
                except OSError:
                    pass
                raise

        try:
            await asyncio.to_thread(write_new)
        except OSError as e:
            raise ToolError(f"No se pudo guardar la imagen: {e.strerror}") from e
        return ToolResult(f"Ilustración SVG guardada en: {target}. Dile al usuario esta ruta exacta.",
                          created_path=str(target))


class GenerateImage(Tool):
    name = "generate_image"
    description = (
        "Generate a real image (realistic, artistic, photo-like) with the cloud AI provider's image model and save it "
        "as PNG/JPG. The prompt is sent to that provider and may cost money. "
        "'prompt' must describe EXACTLY what the user asked for: same subjects, colours, number of items, style and "
        "any text, expanded with composition details (framing, lighting) but WITHOUT adding or changing subjects. "
        "Use create_vector_image instead for icons, logos, diagrams and flat graphics."
    )
    parameters = {"type": "object", "properties": {
        "prompt": {"type": "string", "maxLength": 3000},
        "path": {"type": "string", "maxLength": 1000, "description": "File name or path ending in .png or .jpg"},
        "size": {"type": "string", "enum": ["square", "landscape", "portrait"]}},
        "required": ["prompt", "path"]}
    level = Level.WRITE
    file_arg = "path"

    def summarize(self, args):
        return f"Generar imagen: {str(args.get('prompt', ''))[:120]}"

    def describe(self, args, info):
        where = info.get("path") or args.get("path")
        return f"Generar una imagen con IA y guardarla como {Path(where).name} en {Path(where).parent}"

    def details(self, args):
        return "Prompt que se enviará al proveedor:\n" + str(args.get("prompt", ""))[:1500]

    def prepare(self, args, ctx):
        if ctx.generate_image is None:
            raise ToolError("Tu proveedor actual no genera imágenes. Usa create_vector_image o elige OpenAI, Grok o "
                            "Gemini en Ajustes > Cerebro.")
        target = _resolve_new(ctx, args["path"], (".png", ".jpg", ".jpeg"), "La imagen")
        return {"path": str(target), "folder": str(target.parent), "name": target.name, "can_change_path": True,
                "kind": target.suffix.lstrip("."), "cloud": True}

    async def run(self, args, ctx):
        info = self.prepare(args, ctx)
        target = Path(info["path"])
        data = await ctx.generate_image(args["prompt"], args.get("size", "square"))
        if not data or len(data) < 100:
            raise ToolError("El proveedor no devolvió una imagen.")
        is_png = data[:8] == b"\x89PNG\r\n\x1a\n"
        is_jpg = data[:3] == b"\xff\xd8\xff"
        if not (is_png or is_jpg):
            raise ToolError("El proveedor devolvió un formato de imagen desconocido.")
        if target.suffix.lower() == ".png" and not is_png or target.suffix.lower() != ".png" and not is_jpg:
            target = target.with_suffix(".png" if is_png else ".jpg")  # la extensión siempre coincide con el contenido
            if target.exists():
                raise ToolError("Ese archivo ya existe; elige otro nombre.")

        def write_new() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | (O_NOFOLLOW | O_BINARY), 0o644)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)

        try:
            await asyncio.to_thread(write_new)
        except OSError as e:
            raise ToolError(f"No se pudo guardar la imagen: {e.strerror}") from e
        return ToolResult(f"Imagen guardada en: {target}. Dile al usuario esta ruta exacta.", created_path=str(target))


class GenerateAudio(Tool):
    name = "generate_audio"
    description = ("Turn provided text into a spoken WAV audio file using the user's local Piper voice. "
                   "Create it only inside an allowed folder; the user must confirm.")
    parameters = {"type": "object", "properties": {
        "path": {"type": "string", "maxLength": 1000},
        "text": {"type": "string", "maxLength": 5000}}, "required": ["path", "text"]}
    level = Level.WRITE
    file_arg = "path"

    def summarize(self, args):
        return f"Generar audio WAV en {args.get('path')}"

    def prepare(self, args, ctx):
        target = _resolve_new(ctx, args["path"], (".wav",), "El audio")
        return {"path": str(target), "folder": str(target.parent), "name": target.name, "can_change_path": True,
                "kind": "wav"}

    def details(self, args):
        return str(args.get("text", ""))[:1000]

    async def run(self, args, ctx):
        target = _resolve_new(ctx, args["path"], (".wav",), "El audio")
        target.parent.mkdir(parents=True, exist_ok=True)
        if ctx.generate_audio is None:
            raise ToolError("La generación de audio necesita Piper y un modelo configurado en Ajustes > Multimedia.")
        identity = None
        try:
            # Reserva exclusiva para impedir que Piper siga un enlace simbólico creado en paralelo.
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | (O_NOFOLLOW | O_BINARY), 0o600)
            identity = os.fstat(fd)
            os.close(fd)
            await ctx.generate_audio(args["text"], target)
        except Exception as e:
            if identity is not None:
                try:
                    current = target.lstat()
                    if (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
                        target.unlink()
                except OSError:
                    pass
            if isinstance(e, ToolError):
                raise
            raise ToolError(str(e)) from e
        return ToolResult(f"Audio WAV guardado en: {target}. Dile al usuario esta ruta exacta.", created_path=str(target))
