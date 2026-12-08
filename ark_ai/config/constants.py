"""Constantes compartidas: proveedores de IA soportados."""

# kind = "openai" -> API compatible con OpenAI; "anthropic" -> API nativa de Anthropic.
PROVIDERS: dict[str, dict] = {
    "ollama": {
        "label": "Ollama (local)",
        "base_url": "http://127.0.0.1:11434",
        "needs_key": False,
        "kind": "openai",
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "needs_key": True,
        "kind": "openai",
    },
    "anthropic": {
        "label": "Anthropic (Claude)",
        "base_url": "https://api.anthropic.com",
        "needs_key": True,
        "kind": "anthropic",
    },
    "google": {
        "label": "Google (Gemini)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "needs_key": True,
        "kind": "openai",
    },
    "xai": {
        "label": "Grok (xAI)",
        "base_url": "https://api.x.ai/v1",
        "needs_key": True,
        "kind": "openai",
    },
    "custom": {
        "label": "Compatible con OpenAI (personalizado)",
        "base_url": "",
        "needs_key": True,
        "kind": "openai",
    },
}
PROVIDER_IDS = tuple(PROVIDERS)
CLOUD_PROVIDER_IDS = tuple(p for p in PROVIDERS if p != "ollama")
EXTRA_SECRETS = ("brave",)  # otras claves que se guardan en el almacén seguro

# Proveedores con generación de imágenes (API compatible con OpenAI /images/generations) y su modelo por defecto.
# El modelo se puede cambiar en Ajustes (image_model) si el proveedor lo renombra.
IMAGE_PROVIDERS: dict[str, str] = {
    "openai": "gpt-image-1",
    "xai": "grok-2-image",
    "google": "imagen-3.0-generate-002",
    "custom": "",
}
