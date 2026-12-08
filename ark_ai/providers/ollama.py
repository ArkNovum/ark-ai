"""Detección de Ollama y de los modelos que el PC ya tiene descargados."""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess

from ark_ai.net.transport import NetError, request_bytes

VISION_HINTS = ("llava", "moondream", "vision", "minicpm-v", "bakllava", "gemma3", "qwen2.5vl", "qwen2-vl")


async def _get(url: str):
    return await request_bytes("GET", url, None, None, timeout=4.0, max_bytes=2_000_000)


async def _post(url: str, payload: dict):
    return await request_bytes("POST", url, {"Content-Type": "application/json"},
                               json.dumps(payload).encode(), timeout=6.0, max_bytes=2_000_000)


def nvidia_vram_mb() -> int | None:
    """VRAM total de la primera GPU NVIDIA (si hay nvidia-smi)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5)
        return int(out.stdout.strip().splitlines()[0]) if out.returncode == 0 and out.stdout.strip() else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def fit_advice(size_bytes: int, vram_mb: int | None) -> str:
    """Aviso sencillo de si el modelo cabe en la GPU."""
    gb = size_bytes / 1e9
    if vram_mb is None:
        return "No pude detectar tu GPU: si va lento, prueba un modelo más pequeño."
    # El modelo necesita además memoria para el contexto: margen del ~20 %.
    if gb * 1.2 <= vram_mb / 1024:
        return "Cabe en tu GPU."
    return "Probablemente no cabe entera en tu GPU: Ollama usará también la RAM y será más lento."


async def _is_vision(base: str, name: str) -> bool:
    try:
        status, _, data = await _post(f"{base}/api/show", {"model": name})
        if status == 200:
            caps = json.loads(data).get("capabilities")
            if isinstance(caps, list):
                return "vision" in caps
    except (NetError, ValueError):
        pass
    return any(h in name.lower() for h in VISION_HINTS)


async def detect(base_url: str = "http://127.0.0.1:11434") -> dict:
    base = base_url.rstrip("/")
    from ark_ai.linux import ollama_local
    installed = shutil.which("ollama") is not None or ollama_local.installed()
    try:  # nvidia-smi puede tardar o colgarse: nunca debe bloquear al resto del cerebro
        vram = await asyncio.wait_for(asyncio.to_thread(nvidia_vram_mb), 6.0)
    except (asyncio.TimeoutError, OSError):
        vram = None
    result = {"installed": installed, "running": False, "models": [], "vram_mb": vram,
              "hint": "", "base_url": base}
    try:
        status, _, data = await _get(f"{base}/api/tags")
    except NetError:
        result["hint"] = (
            "Ollama no responde. Ábrelo con 'ollama serve' (o inicia su servicio) y vuelve a buscar."
            if installed else
            "No encuentro Ollama. Instálalo desde https://ollama.com y descarga un modelo con 'ollama pull <modelo>'."
        )
        return result
    if status != 200:
        result["hint"] = f"Ollama respondió con el error {status}."
        return result
    result["running"] = True
    try:
        models = json.loads(data).get("models", [])
    except ValueError:
        models = []
    names = [m.get("name") for m in models if m.get("name")]
    vision = await asyncio.gather(*[_is_vision(base, n) for n in names]) if names else []
    vmap = dict(zip(names, vision))
    for m in models:
        name = m.get("name")
        if not name:
            continue
        det = m.get("details") or {}
        size = int(m.get("size") or 0)
        result["models"].append({
            "name": name, "size_bytes": size, "family": det.get("family", ""),
            "parameters": det.get("parameter_size", ""), "quantization": det.get("quantization_level", ""),
            "vision": vmap.get(name, False), "fit": fit_advice(size, result["vram_mb"]),
        })
    if not result["models"]:
        result["hint"] = "Ollama está activo pero no tiene modelos. Descarga uno con 'ollama pull <modelo>'."
    return result
