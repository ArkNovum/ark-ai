"""Ajustes del programa. Un solo punto de verdad: la tabla `settings` de SQLite.

Todo valor se VALIDA antes de guardarse (tipos, rutas, comandos).
"""
from __future__ import annotations

import copy
import json
import os
import shlex
import shutil
from pathlib import Path
from typing import Any

from ark_ai import paths
from ark_ai.config.constants import PROVIDER_IDS
from ark_ai.memory.db import Database

DEFAULTS: dict[str, Any] = {
    "onboarded": False,
    "provider": "",  # ollama | openai | anthropic | google | xai | custom
    "models": {},  # proveedor -> id de modelo elegido
    "base_urls": {"ollama": "http://127.0.0.1:11434", "custom": ""},
    "allowed_folders": [],  # carpetas que el asistente puede leer/escribir
    "allowed_apps": {},  # etiqueta -> comando (lista blanca para abrir apps)
    "web_enabled": True,
    "search_engine": "duckduckgo",  # duckduckgo | brave
    "limit_tokens_session": 0,  # 0 = sin límite
    "limit_tokens_day": 0,
    "history_messages": 30,
    "direct_responses": True,
    "max_tool_rounds": 6,
    "tts_enabled": True,  # solo habla si hay un modelo de voz (Piper) configurado
    "piper_model": "",
    "stt_model": "base",
    "vision_model": "",  # modelo de Ollama con visión (opcional)
    "save_folder": "",  # carpeta donde se guardan los archivos nuevos si no se indica otra ("" = la primera autorizada)
    "image_model": "",  # modelo de generación de imágenes del proveedor en la nube ("" = el predeterminado)
    "confirm_cloud_reads": True,  # con un proveedor en la nube, pedir permiso antes de enviarle contenido de tus archivos
    "redact_secrets": True,  # censurar claves/contraseñas en el contenido que se envía al modelo
    "retention_days": 0,  # borrar conversaciones y auditoría con más de N días (0 = conservar)
}

# Carpetas del sistema que nunca se pueden autorizar.
_FORBIDDEN_ROOTS = {
    "/", "/etc", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/boot",
    "/proc", "/sys", "/dev", "/var", "/root", "/run", "/opt", "/snap",
}


def _windows_forbidden_roots() -> list[str]:
    """Carpetas del sistema de Windows que nunca se pueden autorizar (en minúsculas)."""
    roots = {os.environ.get(v, "").lower().rstrip("\\") for v in
             ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")}
    return sorted(r for r in roots if r)


class SettingsError(ValueError):
    """Un ajuste tiene un valor no válido (el mensaje se muestra al usuario)."""


def normalize_folder(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise SettingsError("Carpeta no válida.")
    p = Path(raw).expanduser()
    if not p.is_absolute():
        raise SettingsError(f"La carpeta debe ser una ruta absoluta: {raw}")
    real = Path(os.path.realpath(p))
    if not real.is_dir():
        raise SettingsError(f"No existe la carpeta: {raw}")
    s = str(real)
    if os.name == "nt":
        low = s.lower().rstrip("\\")
        for bad in _windows_forbidden_roots():
            if low == bad or low.startswith(bad + "\\"):
                raise SettingsError(f"Por seguridad no se puede autorizar {s}.")
        if len(low) <= 3:  # la raíz de un disco (C:\)
            raise SettingsError(f"Por seguridad no se puede autorizar {s}.")
    else:
        for bad in _FORBIDDEN_ROOTS:
            if s == bad or (bad != "/" and s.startswith(bad + "/")):
                raise SettingsError(f"Por seguridad no se puede autorizar {s}.")
    for protected in paths.protected_dirs():
        pr = Path(os.path.realpath(protected))
        if real == pr or pr in real.parents or real in pr.parents:
            raise SettingsError("Esa carpeta contiene datos internos de ARK AI.")
    return s


def folder_is_allowed(folder: str, roots: list[str]) -> bool:
    real = Path(os.path.realpath(folder))
    return any(real == Path(os.path.realpath(r)) or Path(os.path.realpath(r)) in real.parents for r in roots)


def effective_save_folder(s: dict) -> str:
    """Carpeta donde caen los archivos nuevos: la elegida por el usuario o, si no hay, la primera autorizada."""
    roots = s.get("allowed_folders") or []
    save = s.get("save_folder") or ""
    if save and roots and folder_is_allowed(save, roots):
        return save
    return roots[0] if roots else ""


def validate_app_command(cmd: str) -> str:
    if not isinstance(cmd, str) or not cmd.strip():
        raise SettingsError("Comando de aplicación vacío.")
    try:
        argv = shlex.split(cmd)
    except ValueError as e:
        raise SettingsError(f"Comando mal formado: {e}") from e
    if not argv or shutil.which(argv[0]) is None:
        raise SettingsError(f"No encuentro el programa '{argv[0] if argv else cmd}'.")
    if any(ch in cmd for ch in (";", "|", "&", "`", "$(", ">", "<", "\n")):
        raise SettingsError("El comando no puede contener operadores de shell.")
    return cmd.strip()


def _clean_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if url and not (url.startswith("http://") or url.startswith("https://")):
        raise SettingsError("La dirección debe empezar por http:// o https://")
    return url


class Settings:
    def __init__(self, db: Database):
        self.db = db

    def all(self) -> dict[str, Any]:
        data = copy.deepcopy(DEFAULTS)
        for row in self.db.query("SELECT key, value FROM settings"):
            if row["key"] in data:
                try:
                    data[row["key"]] = json.loads(row["value"])
                except json.JSONDecodeError:
                    pass  # valor corrupto: se usa el valor por defecto
        # Los diccionarios con valores por defecto se completan.
        base = copy.deepcopy(DEFAULTS["base_urls"])
        base.update(data.get("base_urls") or {})
        data["base_urls"] = base
        return data

    def get(self, key: str) -> Any:
        return self.all()[key]

    def update(self, values: dict[str, Any]) -> dict[str, Any]:
        current = self.all()
        clean: dict[str, Any] = {}
        for key, value in values.items():
            if key not in DEFAULTS:
                raise SettingsError(f"Ajuste desconocido: {key}")
            clean[key] = self._validate(key, value, current)
        # La carpeta de guardado debe estar siempre dentro de las carpetas autorizadas.
        folders = clean.get("allowed_folders", current["allowed_folders"])
        save = clean.get("save_folder", current["save_folder"])
        if save and not folder_is_allowed(save, folders):
            if "save_folder" in values:
                raise SettingsError("La carpeta de guardado debe estar dentro de una carpeta autorizada.")
            clean["save_folder"] = ""  # se quitó la carpeta autorizada que contenía la de guardado
        with self.db.transaction():
            for key, value in clean.items():
                self.db.conn.execute(
                    "INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)",
                    (key, json.dumps(value, ensure_ascii=False)),
                )
        return clean

    # ------------------------------------------------------------ validación
    def _validate(self, key: str, value: Any, current: dict[str, Any]) -> Any:
        default = DEFAULTS[key]
        if key == "provider":
            if value != "" and value not in PROVIDER_IDS:
                raise SettingsError("Proveedor no soportado.")
            return value
        if key == "models":
            if not isinstance(value, dict):
                raise SettingsError("'models' debe ser un diccionario.")
            merged = dict(current["models"])
            for prov, model in value.items():
                if prov not in PROVIDER_IDS or not isinstance(model, str) or len(model) > 200:
                    raise SettingsError("Modelo no válido.")
                merged[prov] = model.strip()
            return merged
        if key == "base_urls":
            if not isinstance(value, dict):
                raise SettingsError("'base_urls' debe ser un diccionario.")
            merged = dict(current["base_urls"])
            for prov, url in value.items():
                if prov not in PROVIDER_IDS or not isinstance(url, str):
                    raise SettingsError("Dirección no válida.")
                merged[prov] = _clean_url(url)
            return merged
        if key == "allowed_folders":
            if not isinstance(value, list):
                raise SettingsError("'allowed_folders' debe ser una lista.")
            out: list[str] = []
            for f in value:
                n = normalize_folder(f)
                if n not in out:
                    out.append(n)
            return out
        if key == "allowed_apps":
            if not isinstance(value, dict):
                raise SettingsError("'allowed_apps' debe ser un diccionario.")
            out_apps = {}
            for label, cmd in value.items():
                if not isinstance(label, str) or not label.strip() or len(label) > 40:
                    raise SettingsError("Nombre de aplicación no válido.")
                out_apps[label.strip()] = validate_app_command(cmd)
            return out_apps
        if key == "save_folder":
            if value == "":
                return ""
            return normalize_folder(value)
        if key == "image_model":
            if not isinstance(value, str) or len(value) > 200 or "\x00" in value:
                raise SettingsError("Modelo de imágenes no válido.")
            return value.strip()
        if key == "search_engine":
            if value not in ("duckduckgo", "brave"):
                raise SettingsError("Buscador no soportado.")
            return value
        if key == "stt_model":
            if value not in ("tiny", "base", "small", "medium"):
                raise SettingsError("Modelo de voz no soportado.")
            return value
        if key in ("piper_model", "vision_model"):
            if not isinstance(value, str) or len(value) > 300 or "\x00" in value:
                raise SettingsError(f"Valor no válido para {key}.")
            return value.strip()
        if isinstance(default, bool):
            if not isinstance(value, bool):
                raise SettingsError(f"{key} debe ser verdadero o falso.")
            return value
        if isinstance(default, int):
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 10**10:
                raise SettingsError(f"{key} debe ser un número entero positivo.")
            if key == "retention_days" and not 0 <= value <= 3650:
                raise SettingsError("retention_days debe estar entre 0 y 3650.")
            if key == "history_messages" and not 2 <= value <= 100:
                raise SettingsError("history_messages debe estar entre 2 y 100.")
            if key == "max_tool_rounds" and not 1 <= value <= 12:
                raise SettingsError("max_tool_rounds debe estar entre 1 y 12.")
            return value
        raise SettingsError(f"No sé validar {key}.")  # no debería ocurrir
