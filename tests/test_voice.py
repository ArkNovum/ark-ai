"""Voz y orbe: partir en frases, hablar con Piper (si está instalado) y animar la figura sin logo."""
from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ark_ai.media import tts

VOICE = Path(__file__).resolve().parent.parent / "voices" / "es_ES-davefx-medium.onnx"


class SplitTests(unittest.TestCase):
    def test_short_text_is_one_chunk(self):
        self.assertEqual(tts.split_for_speech("Hola, ¿cómo estás?"), ["Hola, ¿cómo estás?"])

    def test_long_text_is_split_in_sentences_and_nothing_is_lost(self):
        text = " ".join(f"Esta es la frase número {i} y tiene varias palabras para ocupar espacio." for i in range(12))
        chunks = tts.split_for_speech(text)
        self.assertGreater(len(chunks), 3)
        self.assertLessEqual(len(chunks[0]), 160)  # la primera es corta para empezar a hablar pronto
        self.assertTrue(all(len(c) <= 270 for c in chunks))
        self.assertEqual(" ".join(chunks).split(), text.split())

    def test_giant_sentence_is_cut(self):
        chunks = tts.split_for_speech("palabra " * 200)
        self.assertTrue(all(len(c) <= 270 for c in chunks))

    def test_clean_removes_links_and_emojis(self):
        out = tts.clean_for_speech("Mira [esto](https://x.com/a) 😀 **ya**")
        self.assertEqual(out, "Mira esto ya")


@unittest.skipUnless(VOICE.is_file() and tts.piper_command() is not None, "Piper o la voz no están instalados")
class SpeakTests(unittest.TestCase):
    def test_speaks_in_chunks_reports_levels_and_cleans_files(self):
        levels: list[float] = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(tts.paths, "runtime_dir", return_value=Path(tmp)), \
                mock.patch.object(tts, "player_commands", lambda wav: [["sleep", "0.3"]]):
            text = "Hola, soy ARK AI. Ya puedo hablar contigo. Esta es una segunda frase un poco más larga para probar."
            asyncio.run(tts.Speaker().speak(text, str(VOICE), levels.append))
            self.assertEqual(list(Path(tmp).glob("*.wav")), [])
        self.assertGreater(len(levels), 5)
        self.assertEqual(levels[-1], 0.0)

    def test_stop_cancels_and_cleans(self):
        async def run(tmp):
            sp = tts.Speaker()
            task = asyncio.ensure_future(sp.speak("Una frase. Otra frase. Y otra más para que dure.", str(VOICE), lambda v: None))
            await asyncio.sleep(1.2)
            sp.stop()
            await asyncio.wait_for(task, 30)
            return list(Path(tmp).glob("*.wav"))
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(tts.paths, "runtime_dir", return_value=Path(tmp)), \
                mock.patch.object(tts, "player_commands", lambda wav: [["sleep", "5"]]):
            self.assertEqual(asyncio.run(run(tmp)), [])


class OrbTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _orb(self):
        from PySide6.QtCore import QObject, Signal
        from ark_ai.ui.orb import OrbWindow

        class Client(QObject):
            event = Signal(str, dict)
            connected = Signal()

            def __init__(self):
                super().__init__()
                self.sent = []

            def call(self, t, cb=None, **kw):
                self.sent.append((t, kw))
        c = Client()
        return OrbWindow(c), c

    def test_orb_has_no_logo_and_still_paints(self):
        import inspect
        from ark_ai.ui import orb
        self.assertNotIn("ark_ai_logo", inspect.getsource(orb.OrbWindow))
        o, _ = self._orb()
        o._on_event("orb_mode", {"mode": "speaking"})
        for _ in range(5):
            o._tick()
        self.assertFalse(o.grab().isNull())

    def test_speaking_without_volume_events_still_animates(self):
        o, _ = self._orb()
        o._on_event("orb_mode", {"mode": "speaking"})
        for _ in range(30):
            o._t0 -= 0.05
            o._tick()
        self.assertGreater(o._voice, 0.05)
        self.assertTrue(o._ripples)
        o._on_event("orb_mode", {"mode": "idle"})
        for _ in range(60):
            o._tick()
        self.assertLess(o._voice, 0.05)

    def test_voice_menu_actions_call_daemon(self):
        o, c = self._orb()
        o._set_voice(False)
        o._test_voice()
        types = [t for t, _ in c.sent]
        self.assertIn("set_settings", types)
        self.assertIn("speak", types)


if __name__ == "__main__":
    unittest.main()
