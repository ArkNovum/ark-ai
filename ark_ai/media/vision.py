"""Visión local: describe imágenes con un modelo de Ollama que tenga visión. Nada sale a la nube."""
from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

from ark_ai.net.transport import NetError, request_bytes

MAX_IMAGE_BYTES = 8_000_000


class VisionError(Exception):
    pass


def sniff_image(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def _read_image(path: Path) -> bytes:
    size = path.stat().st_size
    if size > MAX_IMAGE_BYTES:
        raise VisionError("La imagen pesa más de 8 MB.")
    data = path.read_bytes()
    if sniff_image(data) is None:
        raise VisionError("Formato no soportado (usa PNG, JPG, GIF o WEBP).")
    return data


async def describe_bytes(base_url: str, model: str, data: bytes, prompt: str) -> str:
    if not model:
        raise VisionError("No hay modelo de visión elegido en Ajustes.")
    payload = {"model": model, "stream": False,
               "messages": [{"role": "user", "content": prompt,
                             "images": [base64.b64encode(data).decode()]}]}
    try:
        status, _, body = await request_bytes(
            "POST", f"{base_url.rstrip('/')}/api/chat", {"Content-Type": "application/json"},
            json.dumps(payload).encode(), timeout=300.0, max_bytes=2_000_000)
    except NetError as e:
        raise VisionError("No pude hablar con Ollama. ¿Está encendido?") from e
    if status != 200:
        raise VisionError(f"Ollama respondió con el error {status}. ¿El modelo '{model}' tiene visión?")
    try:
        return str(json.loads(body)["message"]["content"]).strip() or "(sin descripción)"
    except (ValueError, KeyError) as e:
        raise VisionError("Respuesta inesperada de Ollama.") from e


async def describe_image(base_url: str, model: str, path: Path, prompt: str) -> str:
    data = await asyncio.to_thread(_read_image, path)
    return await describe_bytes(base_url, model, data, prompt)
