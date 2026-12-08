"""El cerebro de ARK AI: un proceso independiente que atiende al chat y a la figura por IPC."""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
from pathlib import Path
from typing import Any, Callable

from ark_ai import __version__, paths
from ark_ai.config.constants import CLOUD_PROVIDER_IDS, EXTRA_SECRETS, IMAGE_PROVIDERS, PROVIDERS
from ark_ai.config.settings import Settings, SettingsError, effective_save_folder
from ark_ai.core import maintenance
from ark_ai.core.agent import Agent, AgentError
from ark_ai.core.personality import PersonalityError, PersonalityStore
from ark_ai.core.prompt import LANGUAGES, TONE_IDS
from ark_ai.core.tasks import TaskManager
from ark_ai.core.usage import LimitExceeded, UsageTracker
from ark_ai.ipc.server import AlreadyRunning, Connection, IPCServer, RequestError
from ark_ai import system_autostart as autostart
from ark_ai.media import capabilities, imagegen, stt, tts, vision, video
from ark_ai.memory.conversations import Conversations
from ark_ai.memory.db import Database
from ark_ai.memory import privacy
from ark_ai.memory.facts import FactStore, MemoryError_
from ark_ai.providers import ollama
from ark_ai.providers.base import ProviderError
from ark_ai.providers.registry import build_provider, secret_name
from ark_ai.security.audit import Audit
from ark_ai.security.permissions import ConfirmationBroker
from ark_ai.security.secrets import SecretsError, SecretsLocked, open_store
from ark_ai.tools.base import ToolContext, ToolError

log = logging.getLogger("ark_ai.daemon")

# Variables de entorno gráficas que la interfaz puede compartir con el daemon
# (así puede abrir aplicaciones aunque lo haya iniciado systemd).
_ENV_WHITELIST = {"DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_SESSION_TYPE",
                  "XDG_CURRENT_DESKTOP", "DBUS_SESSION_BUS_ADDRESS"}


def _user_msg(e: Exception) -> str:
    return getattr(e, "user_message", None) or str(e) or e.__class__.__name__


class Daemon:
    def __init__(self, *, secrets=None, provider_factory: Callable = build_provider):
        paths.ensure_private_dir(paths.data_dir())
        paths.ensure_private_dir(paths.config_dir())
        self.db = Database(paths.db_path())
        self.db.migrate()
        self.secrets = secrets if secrets is not None else open_store(paths.secrets_file())
        self.settings = Settings(self.db)
        self.facts = FactStore(self.db)
        self.convos = Conversations(self.db)
        self.personality = PersonalityStore(self.db)
        self.audit = Audit(self.db)
        self.tasks = TaskManager(self.db)
        self.usage = UsageTracker(self.db, self.settings.all)
        # Cierre brusco anterior: las tareas pendientes se marcan "interrumpidas" y NO se reejecutan.
        self.interrupted_on_start = self.tasks.recover_interrupted()

        self.server = IPCServer(paths.socket_path(), self.handle)
        self.broker = ConfirmationBroker(self.server.broadcast, self.server.has_clients)
        self.recorder = stt.Recorder()
        self.speaker = tts.Speaker()
        self._turn_task: asyncio.Task | None = None
        self._first_token = True
        self._will_speak = False
        self._speaking = False
        self._speak_task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._lock_fd: int | None = None

        ctx = ToolContext(
            settings=self.settings.all, facts=self.facts, forbidden=paths.protected_dirs(),
            get_secret=self._safe_secret, describe_image=self._describe_image,
            describe_video=self._describe_video, generate_audio=self._generate_audio,
            generate_image=self._generate_image)
        self.agent = Agent(
            settings=self.settings, secrets=self.secrets, personality=self.personality,
            facts=self.facts, convos=self.convos, tool_ctx=ctx, broker=self.broker,
            usage=self.usage, audit=self.audit, emit=self._on_agent_event,
            provider_factory=provider_factory)

    # ------------------------------------------------------------ utilidades
    def _safe_secret(self, name: str) -> str | None:
        try:
            return self.secrets.get(name)
        except (SecretsError, UnicodeDecodeError):
            # Una entrada corrupta del llavero no debe bloquear la carga de ajustes.
            log.warning("Se ignoró una credencial ilegible del llavero (%s)", name)
            return None

    def _has_key(self, name: str) -> bool:
        return bool(self._safe_secret(name))

    async def _describe_image(self, path: Path, prompt: str) -> str:
        s = self.settings.all()
        try:
            return await vision.describe_image(s["base_urls"]["ollama"], s["vision_model"], path, prompt)
        except vision.VisionError as e:
            raise ToolError(str(e)) from e

    async def _describe_video(self, path: Path, frames: int) -> str:
        s = self.settings.all()
        base, model = s["base_urls"]["ollama"], s["vision_model"]

        async def describe(data: bytes, prompt: str) -> str:
            return await vision.describe_bytes(base, model, data, prompt)

        try:
            return await video.describe_video(path, frames, describe)
        except (vision.VisionError, video.VideoError) as e:
            raise ToolError(str(e)) from e

    async def _generate_image(self, prompt: str, size: str) -> bytes:
        s = self.settings.all()
        pid = s["provider"]
        if pid not in IMAGE_PROVIDERS:
            raise ToolError("Tu proveedor actual no genera imágenes.")
        info = PROVIDERS[pid]
        base = s["base_urls"].get(pid) or info["base_url"]
        key = self._safe_secret(secret_name(pid)) or ""
        model = s.get("image_model") or IMAGE_PROVIDERS[pid]
        try:
            return await imagegen.generate(pid, base, key, model, prompt, size)
        except imagegen.ImageGenError as e:
            raise ToolError(str(e)) from e

    async def _generate_audio(self, text: str, path: Path) -> None:
        try:
            await tts.generate_file(text, self.settings.all().get("piper_model", ""), path)
        except tts.TtsError as e:
            raise ToolError(str(e)) from e

    def _state(self) -> dict:
        s = self.settings.all()
        persona = self.personality.current()
        prov = s["provider"]
        return {
            "version": __version__,
            "onboarded": s["onboarded"],
            "has_personality": persona is not None,
            "assistant_name": persona["assistant_name"] if persona else "",
            "provider": prov,
            "provider_label": PROVIDERS[prov]["label"] if prov in PROVIDERS else "",
            "model": s["models"].get(prov, "") if prov else "",
            "busy": self._turn_task is not None and not self._turn_task.done(),
            "secrets": {"backend": self.secrets.backend, "locked": self.secrets.is_locked()},
            "usage": self.usage.summary(),
            "interrupted_tasks": self.tasks.unacknowledged_interrupted(),
            "tts_enabled": s["tts_enabled"],
        }

    # -------------------------------------------------------------- eventos
    def _on_agent_event(self, name: str, data: dict) -> None:
        if name == "token" and self._first_token:
            self._first_token = False
            if not self._will_speak:
                self.server.broadcast("orb_mode", {"mode": "speaking"})
        self.server.broadcast(name, data)

    async def _speak(self, text: str) -> None:
        s = self.settings.all()
        self._speaking = True
        self.server.broadcast("orb_mode", {"mode": "speaking"})
        try:
            await self.speaker.speak(text, s["piper_model"], lambda v: self.server.broadcast("level", {"value": round(v, 3)}))
        except tts.TtsError as e:
            self.server.broadcast("notice", {"message": str(e)})
        finally:
            self._speaking = False
            self.server.broadcast("orb_mode", {"mode": "idle"})

    async def _run_turn(self, cid: int, text: str, source: str = "chat") -> None:
        s = self.settings.all()
        # Con voz activada siempre habla; si le hablaste con el micrófono, te responde hablando aunque la tengas apagada.
        self._will_speak = bool((s["tts_enabled"] or source == "voice") and tts.piper_available(s["piper_model"])[0])
        self._first_token = True
        tid = self.tasks.start("chat_turn", text[:80])
        self.server.broadcast("turn_start", {"conversation_id": cid})
        self.server.broadcast("orb_mode", {"mode": "thinking"})
        final = None
        try:
            final = await self.agent.run_turn(cid, text, source=source)
            self.tasks.finish(tid, "done")
        except asyncio.CancelledError:
            self.tasks.finish(tid, "failed", "cancelado")
            self.server.broadcast("turn_cancelled", {})
            self.server.broadcast("orb_mode", {"mode": "idle"})
            return
        except (ProviderError, LimitExceeded, AgentError, SecretsError, ToolError) as e:
            self.tasks.finish(tid, "failed", _user_msg(e))
            self.server.broadcast("turn_error", {"message": _user_msg(e)})
        except Exception:  # noqa: BLE001
            log.exception("fallo inesperado en un turno de chat")
            self.tasks.finish(tid, "failed", "error interno")
            self.server.broadcast("turn_error", {"message": "Ocurrió un error interno. Revisa el registro con 'ark-ai doctor'."})
        finally:
            self._turn_task = None
        if final and self._will_speak:
            await self._speak(final)
        else:
            await asyncio.sleep(0.4)
            self.server.broadcast("orb_mode", {"mode": "idle"})

    # ------------------------------------------------------------ despacho
    async def handle(self, msg: dict, conn: Connection) -> Any:
        t = msg.get("type")
        fn = getattr(self, f"h_{t}", None) if isinstance(t, str) and t.isidentifier() else None
        if fn is None:
            raise RequestError("Orden desconocida.")
        data = {k: v for k, v in msg.items() if k not in ("id", "type")}
        return await fn(data, conn)

    # ------------------------------------------------------------- handlers
    async def h_ping(self, d, conn):
        return {"pong": True}

    async def h_hello(self, d, conn):
        env = d.get("env") or {}
        if isinstance(env, dict):
            for k, v in env.items():
                if k in _ENV_WHITELIST and isinstance(v, str) and len(v) < 500 and "\x00" not in v:
                    os.environ[k] = v
        return {"version": __version__}

    async def h_get_state(self, d, conn):
        return self._state()

    async def h_get_settings(self, d, conn):
        s = self.settings.all()
        s["has_key"] = {p: self._has_key(secret_name(p)) for p in CLOUD_PROVIDER_IDS}
        s["has_key"]["brave"] = self._has_key(secret_name("brave"))
        s["providers"] = {k: {"label": v["label"], "needs_key": v["needs_key"], "base_url": v["base_url"]}
                          for k, v in PROVIDERS.items()}
        return s

    async def h_set_settings(self, d, conn):
        values = d.get("values")
        if not isinstance(values, dict) or "onboarded" in values:
            raise RequestError("Ajustes no válidos.")
        try:
            self.settings.update(values)
        except SettingsError as e:
            raise RequestError(str(e)) from e
        if "retention_days" in values:
            self._apply_retention()
        return await self.h_get_settings({}, conn)

    async def h_get_personality(self, d, conn):
        return {"current": self.personality.current(), "tones": list(TONE_IDS), "languages": LANGUAGES}

    async def h_save_personality(self, d, conn):
        fields = d.get("fields")
        if not isinstance(fields, dict) or not all(isinstance(v, str) for v in fields.values()):
            raise RequestError("Datos de personalidad no válidos.")
        try:
            return self.personality.save(fields)
        except PersonalityError as e:
            raise RequestError(str(e)) from e

    async def h_personality_versions(self, d, conn):
        return self.personality.versions()

    async def h_restore_personality(self, d, conn):
        try:
            return self.personality.restore(d.get("version", 0))
        except PersonalityError as e:
            raise RequestError(str(e)) from e

    async def h_set_api_key(self, d, conn):
        prov, key = d.get("provider"), d.get("key")
        if prov not in (*CLOUD_PROVIDER_IDS, *EXTRA_SECRETS):
            raise RequestError("Proveedor no válido.")
        if not isinstance(key, str) or not 8 <= len(key.strip()) <= 400 or any(c.isspace() for c in key.strip()):
            raise RequestError("La clave no parece válida (sin espacios, entre 8 y 400 caracteres).")
        try:
            self.secrets.set(secret_name(prov), key.strip())
        except SecretsError as e:
            raise RequestError(str(e)) from e
        return {"saved": True}

    async def h_delete_api_key(self, d, conn):
        prov = d.get("provider")
        if prov not in (*CLOUD_PROVIDER_IDS, *EXTRA_SECRETS):
            raise RequestError("Proveedor no válido.")
        try:
            self.secrets.delete(secret_name(prov))
        except SecretsError as e:
            raise RequestError(str(e)) from e
        return {"deleted": True}

    async def h_unlock_secrets(self, d, conn):
        try:
            await asyncio.to_thread(self.secrets.unlock, str(d.get("passphrase", "")))
        except SecretsError as e:
            raise RequestError(str(e)) from e
        return {"locked": self.secrets.is_locked()}

    async def _provider_for(self, prov: Any):
        if prov not in PROVIDERS:
            raise RequestError("Proveedor no válido.")
        try:
            return self.agent.provider_factory(prov, self.settings.all(), self.secrets)
        except (ProviderError, SecretsError) as e:
            raise RequestError(_user_msg(e)) from e

    async def h_list_models(self, d, conn):
        provider = await self._provider_for(d.get("provider"))
        try:
            return await provider.list_models()
        except ProviderError as e:
            raise RequestError(e.user_message) from e

    async def h_test_provider(self, d, conn):
        models = await self.h_list_models(d, conn)
        return {"ok": True, "models": len(models)}

    async def h_detect_ollama(self, d, conn):
        return await ollama.detect(self.settings.get("base_urls")["ollama"])

    async def h_complete_onboarding(self, d, conn):
        s = self.settings.all()
        if not self.personality.current():
            raise RequestError("Falta configurar el nombre y la personalidad del asistente.")
        prov = s["provider"]
        if not prov or not s["models"].get(prov):
            raise RequestError("Falta elegir el cerebro y su modelo.")
        if PROVIDERS[prov]["needs_key"] and not self._has_key(secret_name(prov)):
            raise RequestError("Falta la clave de API del cerebro elegido.")
        self.settings.update({"onboarded": True})
        return self._state()

    # -- chat
    async def h_chat(self, d, conn):
        text = d.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 20000:
            raise RequestError("Mensaje vacío o demasiado largo.")
        if self._turn_task is not None and not self._turn_task.done():
            raise RequestError("Estoy terminando otra respuesta. Espera un momento o cancela.")
        cid = d.get("conversation_id")
        if cid is None or not self.convos.exists(int(cid)):
            cid = self.convos.create()
        source = d.get("source", "chat")
        if source not in ("chat", "voice"):
            source = "chat"
        self._turn_task = asyncio.create_task(self._run_turn(int(cid), text.strip(), source=source))
        return {"conversation_id": int(cid)}

    async def h_cancel(self, d, conn):
        self.speaker.stop()
        self.broker.deny_all()
        if self._turn_task and not self._turn_task.done():
            self._turn_task.cancel()
        return {"cancelled": True}

    async def h_confirm_response(self, d, conn):
        path = d.get("path")
        return {"resolved": self.broker.resolve(str(d.get("request_id", "")), bool(d.get("allow")),
                                                path if isinstance(path, str) and len(path) < 2000 else None)}

    async def h_new_conversation(self, d, conn):
        return {"conversation_id": self.convos.create()}

    async def h_list_conversations(self, d, conn):
        return self.convos.list()

    async def h_get_conversation(self, d, conn):
        cid = d.get("conversation_id")
        if not isinstance(cid, int) or not self.convos.exists(cid):
            raise RequestError("Esa conversación no existe.")
        return self.convos.messages(cid)

    async def h_list_conversation_summaries(self, d, conn):
        return self.convos.past_summaries(limit=50)

    async def h_delete_conversation(self, d, conn):
        cid = d.get("conversation_id")
        if not isinstance(cid, int):
            raise RequestError("Conversación no válida.")
        self.convos.delete(cid)
        return {"deleted": True}

    # -- memoria, uso, auditoría
    async def h_list_memories(self, d, conn):
        return self.facts.list()

    async def h_add_memory(self, d, conn):
        try:
            return {"id": self.facts.add(str(d.get("fact", "")))}
        except MemoryError_ as e:
            raise RequestError(str(e)) from e

    async def h_forget_memory(self, d, conn):
        return {"deleted": self.facts.forget(int(d.get("memory_id", 0)))}

    async def h_usage(self, d, conn):
        return self.usage.summary()

    async def h_reset_session_usage(self, d, conn):
        self.usage.reset_session()
        return self.usage.summary()

    async def h_audit_log(self, d, conn):
        return self.audit.recent(50)

    async def h_ack_interrupted(self, d, conn):
        self.tasks.acknowledge()
        return {"ok": True}

    # -- voz
    async def h_stt_start(self, d, conn):
        try:
            self.recorder.start()
        except stt.SttError as e:
            raise RequestError(str(e)) from e
        except Exception as e:
            log.exception("Fallo inesperado al iniciar el micrófono")
            raise RequestError(f"No se pudo iniciar el micrófono: {type(e).__name__}: {e}") from e
        self.server.broadcast("orb_mode", {"mode": "listening"})
        return {"recording": True}

    async def h_stt_stop(self, d, conn):
        s = self.settings.all()
        lang = (self.personality.current() or {}).get("language", "auto")
        try:
            text = await self.recorder.stop_and_transcribe(s["stt_model"], None if lang == "auto" else lang)
        except stt.SttError as e:
            raise RequestError(str(e)) from e
        except Exception as e:
            log.exception("Fallo inesperado al transcribir el audio")
            raise RequestError(f"No se pudo transcribir el audio: {type(e).__name__}: {e}") from e
        finally:
            self.server.broadcast("orb_mode", {"mode": "idle"})
        return {"text": text}

    async def h_stop_speaking(self, d, conn):
        self.speaker.stop()
        return {"ok": True}

    async def h_speak(self, d, conn):
        """Dice un texto en voz alta (por ejemplo, 'Probar la voz' del menú de la figura)."""
        text = d.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 2000:
            raise RequestError("Texto vacío o demasiado largo.")
        ok, why = tts.piper_available(self.settings.all()["piper_model"])
        if not ok:
            raise RequestError(why)
        if self._speaking or (self._turn_task is not None and not self._turn_task.done()):
            raise RequestError("Estoy ocupado hablando o respondiendo. Espera un momento.")
        self._speak_task = asyncio.create_task(self._speak(text.strip()))
        return {"speaking": True}

    async def h_capabilities(self, d, conn):
        return capabilities.report(self.settings.all())

    # -- sistema
    async def h_autostart_status(self, d, conn):
        return await asyncio.to_thread(autostart.status)

    async def h_autostart_set(self, d, conn):
        if not isinstance(d.get("enabled"), bool):
            raise RequestError("Valor no válido.")
        fn = autostart.enable if d["enabled"] else autostart.disable
        await asyncio.to_thread(fn)
        return await asyncio.to_thread(autostart.status)

    async def h_doctor(self, d, conn):
        rows = await maintenance.run_doctor()
        return [{"status": s, "name": n, "detail": x} for s, n, x in rows]

    async def h_reset_data(self, d, conn):
        if d.get("confirm") != "BORRAR":
            raise RequestError("Falta la confirmación.")
        await self.h_cancel({}, conn)
        await asyncio.sleep(0.1)
        self.db.wipe()
        try:
            self.secrets.wipe()
        except SecretsError:
            pass
        self.usage.reset_session()
        self.server.broadcast("data_reset", {})
        return self._state()

    async def h_shutdown(self, d, conn):
        asyncio.get_running_loop().call_later(0.2, self._stop.set)
        return {"stopping": True}

    # ------------------------------------------------------------ ciclo de vida
    def _acquire_lock(self) -> None:
        run = paths.ensure_private_dir(paths.runtime_dir())
        fd = os.open(run / "daemon.lock", os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0), 0o600)
        try:
            if sys.platform == "win32":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            os.close(fd)
            raise AlreadyRunning("ARK AI ya está en ejecución.") from e
        self._lock_fd = fd

    def _apply_retention(self) -> None:
        days = int(self.settings.all().get("retention_days", 0))
        if days > 0:
            res = privacy.purge_older_than(self.db, days)
            if res["conversations"] or res["audit"]:
                log.info("retención: %s conversaciones y %s registros antiguos borrados", res["conversations"], res["audit"])

    async def h_privacy_info(self, d, conn):
        s = self.settings.all()
        info = privacy.summary(self.db)
        info.update({"provider": s["provider"], "cloud": s["provider"] in CLOUD_PROVIDER_IDS,
                     "retention_days": s["retention_days"], "confirm_cloud_reads": s["confirm_cloud_reads"],
                     "redact_secrets": s["redact_secrets"]})
        return info

    async def h_export_data(self, d, conn):
        from datetime import datetime
        s = self.settings.all()
        folder = effective_save_folder(s)
        if not folder:
            raise RequestError("Primero autoriza una carpeta en Ajustes para guardar la exportación.")
        dest = Path(folder) / f"ark-ai-mis-datos-{datetime.now():%Y%m%d-%H%M%S}.json"
        try:
            return {"path": str(privacy.export_all(self.db, dest))}
        except OSError as e:
            raise RequestError(f"No se pudo exportar: {e.strerror}") from e

    async def start(self) -> None:
        self._acquire_lock()
        self._apply_retention()
        await self.server.start()
        self._ollama_boot = asyncio.ensure_future(self._start_bundled_ollama())
        log.info("ARK AI %s en marcha", __version__)

    async def _start_bundled_ollama(self) -> None:
        """Si la instalación trae su propio Ollama, lo enciende sin bloquear el arranque."""
        from ark_ai.linux import ollama_local
        try:
            url = (self.settings.get("base_urls") or {}).get("ollama", ollama_local.BUNDLED_URL)
            await asyncio.to_thread(ollama_local.ensure_running, url)
        except Exception:  # noqa: BLE001 - nunca debe impedir que el cerebro funcione
            log.exception("No se pudo preparar el Ollama incluido")

    async def stop(self) -> None:
        boot = getattr(self, "_ollama_boot", None)
        if boot is not None and not boot.done():
            boot.cancel()
        self.speaker.stop()
        self.recorder.abort()
        self.broker.deny_all()
        if self._turn_task and not self._turn_task.done():
            self._turn_task.cancel()
            try:
                await self._turn_task
            except (asyncio.CancelledError, Exception):
                pass
        await self.server.stop()
        try:
            from ark_ai.linux import ollama_local
            if ollama_local.installed():
                await asyncio.to_thread(ollama_local.stop)  # el Ollama propio lo arrancó este cerebro
        except Exception:  # noqa: BLE001 - apagar nunca debe fallar por esto
            log.exception("No se pudo detener el Ollama incluido")
        self.db.close()
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None

    async def run_forever(self) -> None:
        await self.start()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, self._stop.set)
            except NotImplementedError:  # Windows: se apaga con «ark-ai stop» o al cerrar sesión
                signal.signal(sig, lambda *_a: loop.call_soon_threadsafe(self._stop.set))
        await self._stop.wait()
        await self.stop()
