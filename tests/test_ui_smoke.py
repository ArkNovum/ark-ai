"""Prueba de humo de la interfaz.

- Si PySide6 está instalado: crea las ventanas de verdad (modo 'offscreen', sin abrir nada en pantalla).
- Si no: usa piezas de Qt simuladas, que sirven para detectar errores de Python en nuestro código
  (nombres mal escritos, argumentos incorrectos...). No valida la apariencia.
"""
import os
import sys
import types
import unittest

try:
    import PySide6  # noqa: F401
    REAL = True
except ImportError:
    REAL = False


def _install_stub():
    class _Meta(type):
        def __getattr__(cls, name):
            if name.startswith("__"):
                raise AttributeError(name)
            return Dummy()

    class Dummy(metaclass=_Meta):
        def __init__(self, *a, **k):
            pass

        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            return Dummy()

        def __call__(self, *a, **k):
            return Dummy()

        def __iter__(self):
            return iter(())

        def _op(self, other):
            return Dummy()

        __or__ = __ror__ = __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = _op
        __truediv__ = __rtruediv__ = _op

        def __lt__(self, o):
            return False

        __gt__ = __le__ = __ge__ = __lt__

        def __float__(self):
            return 0.0

        def __int__(self):
            return 0

        def __index__(self):
            return 0

    def make_module(name):
        mod = types.ModuleType(name)
        cache = {}

        def __getattr__(attr):
            if attr.startswith("__"):
                raise AttributeError(attr)
            if attr not in cache:
                cache[attr] = type(attr, (Dummy,), {})
            return cache[attr]

        mod.__getattr__ = __getattr__
        return mod

    root = make_module("PySide6")
    root.__path__ = []
    sys.modules["PySide6"] = root
    for sub in ("QtCore", "QtGui", "QtWidgets", "QtNetwork"):
        sys.modules[f"PySide6.{sub}"] = make_module(f"PySide6.{sub}")
        setattr(root, sub, sys.modules[f"PySide6.{sub}"])


if not REAL:
    _install_stub()
else:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal  # noqa: E402

SETTINGS = {
    "onboarded": True, "provider": "ollama", "models": {"ollama": "llama3.2:3b"},
    "base_urls": {"ollama": "http://127.0.0.1:11434", "custom": ""}, "allowed_folders": ["/tmp"],
    "allowed_apps": {"Lista": "ls"}, "web_enabled": True, "search_engine": "duckduckgo",
    "limit_tokens_session": 0, "limit_tokens_day": 0, "history_messages": 30, "max_tool_rounds": 6,
    "tts_enabled": False, "piper_model": "", "stt_model": "base", "vision_model": "",
    "has_key": {"openai": True, "anthropic": False, "google": False, "xai": False, "custom": False, "brave": False},
    "providers": {},
}
USAGE = {"session_input": 1, "session_output": 2, "session_total": 3, "today_total": 3,
         "limit_session": 0, "limit_day": 0}
CANNED = {
    "get_state": {"version": "1", "onboarded": True, "has_personality": True, "assistant_name": "Nova",
                  "provider": "ollama", "provider_label": "Ollama (local)", "model": "llama3.2:3b", "busy": False,
                  "secrets": {"backend": "x", "locked": False}, "usage": USAGE, "interrupted_tasks": [],
                  "tts_enabled": False},
    "get_settings": SETTINGS, "set_settings": SETTINGS,
    "get_personality": {"current": {"assistant_name": "Nova", "user_call_name": "Andrés", "tone": "cercano",
                                    "personality": "calmado", "rules": "", "language": "auto", "version": 1},
                        "tones": ["cercano"], "languages": {"es": "Spanish"}},
    "detect_ollama": {"installed": True, "running": True, "vram_mb": 4096, "hint": "", "base_url": "",
                      "models": [{"name": "llama3.2:3b", "size_bytes": 2_000_000_000, "family": "llama",
                                  "parameters": "3B", "quantization": "Q4", "vision": True, "fit": "Cabe en tu GPU."}]},
    "list_conversations": [{"id": 1, "title": "hola", "created_at": "", "updated_at": ""}],
    "get_conversation": [{"id": 1, "role": "user", "content": "hola", "created_at": ""},
                         {"id": 2, "role": "assistant", "content": "¿qué tal?", "created_at": ""}],
    "usage": USAGE, "reset_session_usage": USAGE,
    "capabilities": {k: {"available": False, "reason": "x"} for k in ("stt", "tts", "vision", "video")},
    "autostart_status": {"enabled": False, "systemd_available": False, "service_file": False, "orb_entry": False},
    "list_memories": [{"id": 1, "fact": "le gusta el té", "created_at": ""}],
    "personality_versions": [{"version": 1, "assistant_name": "Nova", "created_at": "2026-12-04T10:00:00"}],
    "doctor": [{"status": "ok", "name": "Python", "detail": "3.12"}],
    "list_models": ["a", "b"], "test_provider": {"ok": True, "models": 2}, "chat": {"conversation_id": 1},
    "stt_stop": {"text": "hola"}, "complete_onboarding": {}, "save_personality": {},
}


class FakeClient(QObject):
    event = Signal(str, dict)
    connected = Signal()
    disconnected = Signal()
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.sent = []

    def call(self, type_, callback=None, **data):
        self.sent.append((type_, data))
        if callback:
            callback(True, CANNED.get(type_, {}))


class UiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if REAL:
            from PySide6.QtWidgets import QApplication
            cls.app = QApplication.instance() or QApplication([])

    def test_tabs_load_and_save(self):
        from ark_ai.ui import tabs
        c = FakeClient()
        for cls in (tabs.PersonalityTab, tabs.BrainTab, tabs.PermissionsTab, tabs.MediaTab, tabs.UsageTab,
                    tabs.MemoryTab, tabs.SystemTab):
            w = cls(c)
            w.load()
            results = []
            w.save(lambda ok, msg, r=results: r.append((ok, msg)))
            self.assertTrue(results, cls.__name__)

    def test_wizard_and_settings(self):
        from ark_ai.ui.wizard import OnboardingDialog, SettingsDialog
        c = FakeClient()
        dlg = OnboardingDialog(c)
        dlg._next()  # bienvenida
        self.assertIn("get_personality", [t for t, _ in c.sent])
        SettingsDialog(c)._save()

    def test_chat_window_flow(self):
        from ark_ai.ui.chat import ChatWindow
        c = FakeClient()
        w = ChatWindow(c)
        w._on_connected()
        w.input.setPlainText("hola") if hasattr(w.input, "setPlainText") else None
        w.send()
        for name, data in (("turn_start", {}), ("token", {"text": "Hola"}), ("tool_start", {"summary": "x", "level": "read"}),
                           ("tool_end", {"ok": False, "note": "n"}), ("usage", USAGE),
                           ("message_done", {"text": "Hola", "conversation_id": 1}),
                           ("turn_error", {"message": "boom"}), ("turn_cancelled", {}), ("notice", {"message": "m"})):
            w._on_event(name, data)
        w.refresh_conversations()
        w.new_conversation()
        types_sent = [t for t, _ in c.sent]
        self.assertIn("chat", types_sent)
        self.assertIn("list_conversations", types_sent)
        chat_call = [d for t, d in c.sent if t == "chat"][-1]
        self.assertNotIn("id", chat_call)  # 'id' está reservado por el protocolo

    def test_orb_events_and_paint(self):
        from ark_ai.ui.orb import OrbWindow, make_icon
        c = FakeClient()
        o = OrbWindow(c)
        make_icon()
        for name, data in (("orb_mode", {"mode": "thinking"}), ("turn_start", {}), ("token", {"text": "a"}),
                           ("orb_mode", {"mode": "speaking"}), ("level", {"value": 0.8}),
                           ("message_done", {"text": "fin"}), ("turn_error", {"message": "x"}),
                           ("orb_mode", {"mode": "idle"})):
            o._on_event(name, data)
        for _ in range(3):
            o._tick()
        o.paintEvent(None) if not REAL else o.repaint()
        o.toggle_listening()
        self.assertIn("stt_start", [t for t, _ in c.sent])

    def test_no_reserved_field_names_in_calls(self):
        """Ningún .call(...) del código puede usar 'id=' ni 'type=' como dato (chocan con el protocolo)."""
        import re
        from pathlib import Path
        bad = []
        for f in Path("ark_ai/ui").glob("*.py"):
            for n, line in enumerate(f.read_text().splitlines(), 1):
                if ".call(" in line and re.search(r"[(,]\s*(id|type)\s*=", line):
                    bad.append(f"{f}:{n}")
        self.assertEqual(bad, [])


class GeometryTests(unittest.TestCase):
    def test_icosahedron(self):
        from ark_ai.ui import geometry
        self.assertEqual((len(geometry.VERTICES), len(geometry.EDGES)), (12, 30))
        pts = geometry.project(1.0, 80, 300)
        self.assertEqual(len(pts), 12)
        self.assertTrue(all(0 < x < 300 and 0 < y < 300 for x, y, _ in pts))


if __name__ == "__main__":
    unittest.main()
