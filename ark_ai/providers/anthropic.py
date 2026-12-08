"""Cliente nativo de la API de Anthropic (Claude)."""
from __future__ import annotations

import json
from typing import Any, AsyncIterator

from ark_ai.providers.base import (
    Message, Provider, ProviderError, TextDelta, ToolCall, ToolCallEvent, ToolSpec,
    UsageEvent, get_json, open_with_retry,
)

API_VERSION = "2023-06-01"


class AnthropicProvider(Provider):
    def __init__(self, api_key: str, base_url: str = "https://api.anthropic.com",
                 label: str = "Anthropic", timeout: float = 120.0, max_tokens: int = 4096):
        self.id = "anthropic"
        self.label = label
        self.base_url = base_url.rstrip("/")
        self._key = api_key
        self._timeout = timeout
        self._max_tokens = max_tokens

    def _headers(self) -> dict:
        return {"Content-Type": "application/json", "x-api-key": self._key,
                "anthropic-version": API_VERSION, "Accept": "text/event-stream"}

    @staticmethod
    def _convert(messages: list[Message]) -> list[dict]:
        out: list[dict] = []
        for m in messages:
            if m["role"] == "assistant":
                blocks: list[dict] = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": m["content"]})
                for c in m.get("tool_calls") or []:
                    blocks.append({"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments})
                out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "..."}]})
            elif m["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) \
                        and out[-1]["content"] and out[-1]["content"][0].get("type") == "tool_result":
                    out[-1]["content"].append(block)  # varios resultados juntos en un solo mensaje
                else:
                    out.append({"role": "user", "content": [block]})
            else:
                out.append({"role": "user", "content": m["content"]})
        return out

    async def stream(self, *, model: str, system: str, messages: list[Message],
                     tools: list[ToolSpec] | None = None) -> AsyncIterator[Any]:
        payload: dict[str, Any] = {
            "model": model, "max_tokens": self._max_tokens, "system": system,
            "messages": self._convert(messages), "stream": True,
        }
        if tools:
            payload["tools"] = [{"name": t.name, "description": t.description, "input_schema": t.parameters}
                                for t in tools]
        handle = await open_with_retry(
            "POST", f"{self.base_url}/v1/messages", self._headers(),
            json.dumps(payload).encode("utf-8"), label=self.label, timeout=self._timeout)
        blocks: dict[int, dict] = {}
        in_tokens = out_tokens = 0
        try:
            async for raw in handle.lines():
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                try:
                    ev = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                t = ev.get("type")
                if t == "message_start":
                    in_tokens = int((ev.get("message", {}).get("usage") or {}).get("input_tokens") or 0)
                elif t == "content_block_start":
                    cb = ev.get("content_block") or {}
                    if cb.get("type") == "tool_use":
                        blocks[ev["index"]] = {"id": cb.get("id", ""), "name": cb.get("name", ""), "json": ""}
                elif t == "content_block_delta":
                    d = ev.get("delta") or {}
                    if d.get("type") == "text_delta" and d.get("text"):
                        yield TextDelta(d["text"])
                    elif d.get("type") == "input_json_delta" and ev.get("index") in blocks:
                        blocks[ev["index"]]["json"] += d.get("partial_json", "")
                elif t == "content_block_stop":
                    b = blocks.pop(ev.get("index"), None)
                    if b:
                        try:
                            args = json.loads(b["json"]) if b["json"].strip() else {}
                            if not isinstance(args, dict):
                                args = {}
                        except json.JSONDecodeError:
                            args = {"_parse_error": True}
                        yield ToolCallEvent(ToolCall(b["id"], b["name"], args))
                elif t == "message_delta":
                    out_tokens = int((ev.get("usage") or {}).get("output_tokens") or out_tokens)
                elif t == "error":
                    err = ev.get("error") or {}
                    kind = "server" if err.get("type") in ("overloaded_error", "api_error") else "bad_request"
                    raise ProviderError(f"{self.label} devolvió un error: {err.get('message', 'desconocido')}",
                                        kind=kind, detail=str(err.get("message", "")))
                elif t == "message_stop":
                    break
        finally:
            handle.close()
        yield UsageEvent(in_tokens, out_tokens)

    async def list_models(self) -> list[str]:
        h = {"x-api-key": self._key, "anthropic-version": API_VERSION}
        data = await get_json(f"{self.base_url}/v1/models?limit=100", h, self.label)
        return sorted({m["id"] for m in data.get("data", []) if isinstance(m, dict) and m.get("id")})
