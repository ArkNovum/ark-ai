"""Interfaz común de proveedores de IA (solo texto) y manejo de errores con reintentos."""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable

from ark_ai.net import transport
from ark_ai.net.transport import NetError, StreamHandle, open_stream


# ------------------------------------------------------------------ datos
@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class TextDelta:
    text: str


@dataclass
class ToolCallEvent:
    call: ToolCall


@dataclass
class UsageEvent:
    input_tokens: int
    output_tokens: int


# Mensajes internos (iguales para todos los proveedores):
#   {"role": "user", "content": str}
#   {"role": "assistant", "content": str, "tool_calls": [ToolCall, ...]}
#   {"role": "tool", "tool_call_id": str, "name": str, "content": str}
Message = dict[str, Any]


# ---------------------------------------------------------------- errores
class ProviderError(Exception):
    """Error de un proveedor con mensaje entendible para el usuario.

    kind: auth | quota | rate_limit | network | model | bad_request | server | protocol
    """

    def __init__(self, user_message: str, *, kind: str = "server", retryable: bool = False,
                 retry_after: float | None = None, detail: str = ""):
        super().__init__(user_message)
        self.user_message = user_message
        self.kind = kind
        self.retryable = retryable
        self.retry_after = retry_after
        self.detail = detail


_QUOTA_WORDS = (
    "insufficient_quota", "exceeded your current quota", "credit balance",
    "insufficient credits", "out of credits", "billing", "insufficient funds",
    "plan and billing", "spending limit", "resource_exhausted",
)


def _extract_message(body: bytes | None) -> str:
    text = (body or b"").decode("utf-8", "replace")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return text[:300]
    if isinstance(data, list) and data:
        data = data[0]
    if isinstance(data, dict):
        err = data.get("error", data)
        if isinstance(err, dict):
            return str(err.get("message") or err)[:300]
        return str(err)[:300]
    return text[:300]


def classify_http_error(status: int, body: bytes | None, headers: dict, label: str) -> ProviderError:
    detail = _extract_message(body)
    low = (body or b"").decode("utf-8", "replace").lower()
    if status in (401, 403):
        return ProviderError(f"La clave de API de {label} no es válida o no tiene permiso. Revísala en Ajustes.",
                             kind="auth", detail=detail)
    if status == 402 or (status in (400, 429, 403) and any(w in low for w in _QUOTA_WORDS)):
        return ProviderError(f"Tu cuenta de {label} no tiene créditos o llegó a su límite de gasto.",
                             kind="quota", detail=detail)
    if status == 429:
        retry = None
        raw = {k.lower(): v for k, v in headers.items()}.get("retry-after")
        try:
            retry = min(float(raw), 20.0) if raw else None
        except ValueError:
            retry = None
        return ProviderError(f"{label} está limitando las peticiones (demasiadas seguidas). Intenta en unos segundos.",
                             kind="rate_limit", retryable=True, retry_after=retry, detail=detail)
    if status == 404:
        return ProviderError(f"{label} no encontró el modelo elegido. Cambia el modelo en Ajustes.",
                             kind="model", detail=detail)
    if status in (500, 502, 503, 504, 529):
        return ProviderError(f"{label} tiene problemas en este momento (error {status}).",
                             kind="server", retryable=True, detail=detail)
    return ProviderError(f"{label} rechazó la petición: {detail or status}", kind="bad_request", detail=detail)


async def open_with_retry(method: str, url: str, headers: dict, body: bytes, *, label: str,
                          timeout: float, retries: int = 3,
                          classify: Callable = classify_http_error) -> StreamHandle:
    """Abre la conexión; reintenta con espera creciente si es un fallo temporal."""
    attempt = 0
    while True:
        try:
            handle = await open_stream(method, url, headers, body, timeout=timeout)
        except NetError as e:
            if attempt < retries:
                await transport.SLEEP(min(2 ** attempt, 8))
                attempt += 1
                continue
            raise ProviderError(
                f"No hay conexión con {label}. Revisa tu internet (o que Ollama esté encendido).",
                kind="network", detail=str(e)) from e
        if handle.status < 400:
            return handle
        err = classify(handle.status, handle.error_body, handle.headers, label)
        handle.close()
        if err.retryable and attempt < retries:
            await transport.SLEEP(err.retry_after if err.retry_after is not None else min(2 ** attempt, 8))
            attempt += 1
            continue
        raise err


async def get_json(url: str, headers: dict, label: str, timeout: float = 20.0) -> Any:
    try:
        status, hdrs, data = await transport.request_bytes("GET", url, headers, None, timeout=timeout)
    except NetError as e:
        raise ProviderError(f"No hay conexión con {label}.", kind="network", detail=str(e)) from e
    if status >= 400:
        raise classify_http_error(status, data, hdrs, label)
    try:
        return json.loads(data.decode("utf-8", "replace"))
    except json.JSONDecodeError as e:
        raise ProviderError(f"Respuesta inesperada de {label}.", kind="protocol") from e


# --------------------------------------------------------------- interfaz
class Provider(ABC):
    id: str = ""
    label: str = ""

    @abstractmethod
    def stream(self, *, model: str, system: str, messages: list[Message],
               tools: list[ToolSpec] | None = None) -> AsyncIterator[Any]:
        """Genera eventos TextDelta / ToolCallEvent / UsageEvent."""

    @abstractmethod
    async def list_models(self) -> list[str]:
        ...
