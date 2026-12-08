"""Memoria persistente: guardar (con confirmación), buscar y olvidar."""
from __future__ import annotations

from ark_ai.memory.facts import MemoryError_
from ark_ai.security.permissions import Level
from ark_ai.tools.base import Tool, ToolContext, ToolError, ToolResult


class Remember(Tool):
    name = "remember"
    description = ("Save a short fact about the user to long-term memory. Only use it when the user asks "
                   "you to remember something; the user must confirm.")
    parameters = {"type": "object", "properties": {"fact": {"type": "string", "maxLength": 500}},
                  "required": ["fact"]}
    level = Level.WRITE

    def summarize(self, args):
        return f"Guardar en la memoria: «{args.get('fact', '')[:200]}»"

    async def run(self, args, ctx):
        try:
            mid = ctx.facts.add(args["fact"])
        except MemoryError_ as e:
            raise ToolError(str(e)) from e
        return ToolResult(f"Recuerdo guardado (id {mid}).")


class Recall(Tool):
    name = "recall"
    description = "Search the user's saved memories."
    parameters = {"type": "object", "properties": {"query": {"type": "string", "maxLength": 200}},
                  "required": ["query"]}

    async def run(self, args, ctx):
        found = ctx.facts.search(args["query"])
        if not found:
            return ToolResult("No hay recuerdos que coincidan.")
        return ToolResult("\n".join(f"[{m['id']}] {m['fact']}" for m in found))


class Forget(Tool):
    name = "forget"
    description = "Delete one saved memory by its id. The user must confirm."
    parameters = {"type": "object", "properties": {"id": {"type": "integer", "minimum": 1}},
                  "required": ["id"]}
    level = Level.WRITE

    def summarize(self, args):
        return f"Borrar el recuerdo número {args.get('id')}"

    async def run(self, args, ctx):
        if not ctx.facts.forget(args["id"]):
            raise ToolError("No existe un recuerdo con ese id.")
        return ToolResult("Recuerdo borrado.")
