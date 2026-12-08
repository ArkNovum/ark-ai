"""Generación de imágenes reales con el proveedor en la nube (endpoint compatible con OpenAI)."""
from __future__ import annotations

import asyncio
import base64
import json

from ark_ai.net.fetch import FetchError, safe_fetch
from ark_ai.net.transport import NetError, request_bytes
from ark_ai.security.audit import redact


class ImageGenError(Exception):
    """Mensaje pensado para mostrarse al usuario."""


def _size_for(provider_id: str, model: str, size: str) -> str | None:
    m = model.lower()
    if provider_id == "openai" and m.startswith("gpt-image"):
        return {"square": "1024x1024", "landscape": "1536x1024", "portrait": "1024x1536"}.get(size, "1024x1024")
    if provider_id == "openai" and m.startswith("dall-e-3"):
        return {"square": "1024x1024", "landscape": "1792x1024", "portrait": "1024x1792"}.get(size, "1024x1024")
    return None  # xAI, Google y otros eligen su propio tamaño: no se envía (algunos rechazan el parámetro)


async def generate(provider_id: str, base_url: str, api_key: str, model: str, prompt: str, size: str = "square") -> bytes:
    if not model:
        raise ImageGenError("Indica el modelo de imágenes en Ajustes (image_model) para este proveedor.")
    payload: dict = {"model": model, "prompt": prompt, "n": 1}
    sz = _size_for(provider_id, model, size)
    if sz:
        payload["size"] = sz
    if not (provider_id == "openai" and model.lower().startswith("gpt-image")):
        payload["response_format"] = "b64_json"  # gpt-image-* siempre devuelve base64 y rechaza este parámetro
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    url = base_url.rstrip("/") + "/images/generations"
    try:
        status, _, body = await request_bytes("POST", url, headers, json.dumps(payload).encode("utf-8"),
                                              timeout=240.0, max_bytes=40_000_000)
    except NetError as e:
        raise ImageGenError(f"No pude conectar con el proveedor de imágenes: {redact(str(e))}") from e
    if status >= 400:
        detail = ""
        try:
            detail = json.loads(body[:20000]).get("error", {}).get("message", "")
        except (ValueError, AttributeError):
            pass
        if status in (401, 403):
            raise ImageGenError("El proveedor rechazó la clave para generar imágenes (revisa la clave y que tu cuenta "
                                "tenga acceso al modelo de imágenes).")
        raise ImageGenError(f"El proveedor no pudo generar la imagen ({status}). {redact(detail)[:300]}".strip())
    try:
        item = json.loads(body)["data"][0]
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise ImageGenError("Respuesta inesperada del proveedor de imágenes.") from e
    if item.get("b64_json"):
        try:
            return base64.b64decode(item["b64_json"], validate=False)
        except ValueError as e:
            raise ImageGenError("La imagen recibida está dañada.") from e
    if item.get("url"):
        try:
            res = await asyncio.to_thread(safe_fetch, item["url"], max_bytes=25_000_000, timeout=60.0)
        except FetchError as e:
            raise ImageGenError(f"No se pudo descargar la imagen generada: {e}") from e
        return res.body
    raise ImageGenError("El proveedor no devolvió ninguna imagen.")
