"""Qué módulos multimedia están disponibles en este equipo (para mostrar en Ajustes y en 'doctor')."""
from __future__ import annotations

import shutil

from ark_ai.hostos import IS_WIN
from ark_ai.media import stt, tts


def report(settings: dict) -> dict:
    stt_ok = stt.faster_whisper_available() and stt.recorder_command(__import__("pathlib").Path("x.wav")) is not None
    stt_why = ""
    if not stt.faster_whisper_available():
        stt_why = "Falta faster-whisper (pip install faster-whisper)."
    elif not stt_ok:
        stt_why = ("Falta el componente de grabación (sounddevice) o no hay micrófono."
                   if IS_WIN else "Falta arecord o parecord para usar el micrófono.")
    tts_ok, tts_why = tts.piper_available(settings.get("piper_model", ""))
    ffmpeg = shutil.which("ffmpeg") is not None
    vision_model = settings.get("vision_model", "")
    return {
        "stt": {"available": stt_ok, "reason": stt_why},
        "tts": {"available": tts_ok, "reason": tts_why},
        "vision": {"available": bool(vision_model),
                   "reason": "" if vision_model else "Elige un modelo de Ollama con visión en Ajustes."},
        "video": {"available": bool(vision_model) and ffmpeg,
                  "reason": "" if (vision_model and ffmpeg) else "Necesita ffmpeg y un modelo con visión."},
    }
