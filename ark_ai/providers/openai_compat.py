"""Cliente para cualquier API compatible con OpenAI: OpenAI, Grok (xAI), Gemini, Ollama, etc."""
from __future__ import annotations

import json
from typing import Any, AsyncIterator

from ark_ai.providers.base import (
    Message, Provider, ProviderError, TextDelta, ToolCall, ToolCallEvent, ToolSpec,
    UsageEvent, get_json, open_with_retry,
)


class OpenAICompat(Provider):
    def __init__(self, provider_id: str, label: str, base_url: str, api_key: str = "",
                 include_usage: bool = False, timeout: float = 120.0):
        self.id = provider_id
        self.label = label
        self.base_url = base_url.rstrip("/")
        self._key = api_key
        self._include_usage = include_usage
        self._timeout = timeout

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if self._key:
            h["Authorization"] = f"Bearer {self._key}"
        return h

    # ------------------------------------------------------ conversión de mensajes
    @staticmethod
    def _convert(system: str, messages: list[Message]) -> list[dict]:
        out: list[dict] = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "assistant" and m.get("tool_calls"):
                out.append({
                    "role": "assistant",
                    "content": m.get("content") or None,
                    "tool_calls": [
                        {"id": c.id, "type": "function",
                         "function": {"name": c.name, "arguments": json.dumps(c.arguments, ensure_ascii=False)}}
                        for c in m["tool_calls"]
                    ],
                })
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        return out

    async def _open(self, payload: dict):
        return await open_with_retry(
            "POST", f"{self.base_url}/chat/completions", self._headers(),
            json.dumps(payload).encode("utf-8"), label=self.label, timeout=self._timeout,
        )

    async def stream(self, *, model: str, system: str, messages: list[Message],
                     tools: list[ToolSpec] | None = None) -> AsyncIterator[Any]:
        payload: dict[str, Any] = {
            "model": model, "messages": self._convert(system, messages), "stream": True,
        }
        if self._include_usage:
            payload["stream_options"] = {"include_usage": True}
        if tools:
            payload["tools"] = [
                {"type": "function",
                 "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
                for t in tools
            ]
        try:
            handle = await self._open(payload)
        except ProviderError as e:
            # Algunos modelos (p. ej. locales de Ollama) no aceptan herramientas: reintenta sin ellas.
            if tools and e.kind == "bad_request" and "tool" in (e.detail or "").lower():
                payload.pop("tools", None)
                handle = await self._open(payload)
            else:
                raise
        acc: dict[int, dict] = {}
        try:
            async for raw in handle.lines():
                line = raw.decode("utf-8", "replace").strip()
                if not line or line.startswith(":") or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if chunk.get("error"):
                    err = chunk["error"]
                    msg = err.get("message") if isinstance(err, dict) else str(err)
                    raise ProviderError(f"{self.label} devolvió un error: {msg}", kind="server", detail=str(msg))
                usage = chunk.get("usage")
                if usage:
                    yield UsageEvent(int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        yield TextDelta(delta["content"])
                    for tc in delta.get("tool_calls") or []:
                        idx = tc.get("index")
                        if idx is None:
                            idx = len(acc)
                        slot = acc.setdefault(idx, {"id": "", "name": "", "args": ""})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] = fn["name"]
                        if fn.get("arguments"):
                            a = fn["arguments"]
                            slot["args"] += a if isinstance(a, str) else json.dumps(a)
        finally:
            handle.close()
        for idx in sorted(acc):
            slot = acc[idx]
            if not slot["name"]:
                continue
            try:
                args = json.loads(slot["args"]) if slot["args"].strip() else {}
                if not isinstance(args, dict):
                    args = {}
            except json.JSONDecodeError:
                args = {"_parse_error": True}
            yield ToolCallEvent(ToolCall(slot["id"] or f"call_{idx}", slot["name"], args))

    async def list_models(self) -> list[str]:
        h = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        data = await get_json(f"{self.base_url}/models", h, self.label)
        items = data.get("data") if isinstance(data, dict) else data
        ids = []
        for it in items or []:
            mid = it.get("id") if isinstance(it, dict) else None
            if mid:
                ids.append(mid[7:] if mid.startswith("models/") else mid)
        return sorted(set(ids))
