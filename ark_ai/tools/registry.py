"""Arma el conjunto de herramientas según los ajustes del usuario."""
from __future__ import annotations

from ark_ai.config.constants import IMAGE_PROVIDERS
from ark_ai.tools.base import ToolContext, ToolRegistry
from ark_ai.tools.files import ListDir, ReadFile, WriteFile
from ark_ai.tools.media_tools import AnalyzeImage, AnalyzeVideo, CreateVectorImage, GenerateAudio, GenerateImage
from ark_ai.tools.system import OpenApp, OpenUrl, SetVolume
from ark_ai.tools.web import FetchPage, WebSearch


def build_registry(ctx: ToolContext) -> ToolRegistry:
    s = ctx.settings()
    reg = ToolRegistry()
    if s["allowed_folders"]:
        for t in (ListDir(), ReadFile(), WriteFile()):
            reg.register(t)
        reg.register(CreateVectorImage())
        if ctx.generate_image is not None and s["provider"] in IMAGE_PROVIDERS:
            reg.register(GenerateImage())
        reg.register(GenerateAudio())
    if s["web_enabled"]:
        reg.register(WebSearch())
        reg.register(FetchPage())
    for t in (OpenUrl(), SetVolume()):
        reg.register(t)
    if s["allowed_apps"]:
        reg.register(OpenApp())
    if s["vision_model"] and s["allowed_folders"]:
        reg.register(AnalyzeImage())
        reg.register(AnalyzeVideo())
    return reg
