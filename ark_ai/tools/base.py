"""Base de las herramientas del asistente."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ark_ai.providers.base import ToolSpec
from ark_ai.security.permissions import Level


@dataclass
class ToolResult:
    text: str
    untrusted: bool = False  # True = contenido externo (web, archivos...)
    source: str = ""
    created_path: str = ""  # archivo que creó la herramienta (la interfaz ofrece abrirlo)


class ToolError(Exception):
    """Fallo esperado de una herramienta; el mensaje se le devuelve al modelo."""


@dataclass
class ToolContext:
    settings: Callable[[], dict]
    facts: Any  # FactStore
    forbidden: list[Path] = field(default_factory=list)
    get_secret: Callable[[str], str | None] = lambda name: None
    fetch: Callable[..., Any] | None = None  # inyectable en pruebas
    describe_image: Callable[..., Any] | None = None  # async (path, prompt) -> str
    describe_video: Callable[..., Any] | None = None  # async (path, frames) -> str
    generate_audio: Callable[..., Any] | None = None  # async (text, path) -> None
    generate_image: Callable[..., Any] | None = None  # async (prompt, size) -> bytes (PNG/JPEG)


class Tool:
    name = ""
    description = ""
    parameters: dict = {"type": "object", "properties": {}}
    level = Level.READ
    sends_content = False  # True si lo que lee viaja al proveedor de IA (se avisa si es un servicio en la nube)
    file_arg = ""  # argumento con la ruta de destino; el usuario puede cambiarla al confirmar

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, self.parameters)

    def summarize(self, args: dict) -> str:
        return f"{self.name}({json.dumps(args, ensure_ascii=False)[:300]})"

    def details(self, args: dict) -> str:
        return ""

    def prepare(self, args: dict, ctx: "ToolContext") -> dict:
        """Valida los argumentos ANTES de pedir permiso (así no se molesta al usuario por algo que fallará).

        Devuelve datos para mostrar en la confirmación: path, folder, overwrite, preview...
        Lanza ToolError si la acción no se puede hacer.
        """
        return {}

    def describe(self, args: dict, info: dict) -> str:
        return self.summarize(args)

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:  # pragma: no cover
        raise NotImplementedError


_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool,
          "array": list, "object": dict}


def validate_args(schema: dict, args: Any) -> str | None:
    """Validación mínima de los argumentos que pide el modelo. Devuelve un error o None."""
    if not isinstance(args, dict):
        return "Los argumentos deben ser un objeto."
    if args.get("_parse_error"):
        return "Los argumentos no eran JSON válido."
    props = schema.get("properties", {})
    for req in schema.get("required", []):
        if req not in args:
            return f"Falta el argumento '{req}'."
    for key, val in args.items():
        spec = props.get(key)
        if spec is None:
            return f"Argumento desconocido: '{key}'."
        want = _TYPES.get(spec.get("type", ""))
        if want and (not isinstance(val, want) or (spec["type"] in ("integer", "number") and isinstance(val, bool))):
            return f"'{key}' debe ser de tipo {spec['type']}."
        if "enum" in spec and val not in spec["enum"]:
            return f"'{key}' debe ser uno de: {', '.join(map(str, spec['enum']))}."
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            if "minimum" in spec and val < spec["minimum"]:
                return f"'{key}' es menor que {spec['minimum']}."
            if "maximum" in spec and val > spec["maximum"]:
                return f"'{key}' es mayor que {spec['maximum']}."
        if isinstance(val, str) and len(val) > spec.get("maxLength", 100_000):
            return f"'{key}' es demasiado largo."
    return None


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def specs(self) -> list[ToolSpec]:
        return [t.spec() for t in self._tools.values()]

    def names(self) -> list[str]:
        return list(self._tools)
