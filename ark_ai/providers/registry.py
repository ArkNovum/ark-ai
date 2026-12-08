"""Construye el proveedor activo a partir de los ajustes y del almacén de claves."""
from __future__ import annotations

from ark_ai.config.constants import PROVIDERS
from ark_ai.providers.anthropic import AnthropicProvider
from ark_ai.providers.base import Provider, ProviderError
from ark_ai.providers.openai_compat import OpenAICompat


def secret_name(provider_id: str) -> str:
    return f"api_key:{provider_id}"


def build_provider(provider_id: str, settings: dict, secrets) -> Provider:
    info = PROVIDERS.get(provider_id)
    if info is None:
        raise ProviderError("No hay un cerebro configurado. Abre Ajustes y elige uno.", kind="bad_request")
    base = settings["base_urls"].get(provider_id) or info["base_url"]
    key = ""
    if info["needs_key"]:
        key = secrets.get(secret_name(provider_id)) or ""
        if not key:
            raise ProviderError(f"Falta la clave de API de {info['label']}. Añádela en Ajustes.", kind="auth")
    if provider_id == "ollama":
        return OpenAICompat("ollama", info["label"], base.rstrip("/") + "/v1", "", timeout=600.0)
    if provider_id == "anthropic":
        return AnthropicProvider(key, base, info["label"])
    if provider_id == "custom" and not base:
        raise ProviderError("Falta la dirección (base URL) del servicio personalizado.", kind="bad_request")
    return OpenAICompat(provider_id, info["label"], base, key, include_usage=provider_id in ("openai", "xai"))
