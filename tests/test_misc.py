import os
import struct
import subprocess
import sys
import time
import unittest
import wave
from pathlib import Path

from ark_ai.cli import build_parser
from ark_ai.linux import autostart
from ark_ai.media import tts
from tests.helpers import IsolatedHome

ROOT = Path(__file__).resolve().parent.parent


class AutostartTests(unittest.TestCase, IsolatedHome):
    def setUp(self):
        self.setup_home()

    def tearDown(self):
        self.teardown_home()

    def test_enable_disable_without_systemctl(self):
        self.assertFalse(autostart.status()["enabled"])
        autostart.enable(use_systemctl=False)
        entry = autostart.orb_entry_path()
        self.assertTrue(entry.exists())
        text = entry.read_text()
        self.assertIn("-m ark_ai orb", text)
        self.assertTrue(text.startswith("[Desktop Entry]"))
        self.assertNotIn("sudo", text)
        self.assertTrue(autostart.status()["enabled"])
        autostart.disable(use_systemctl=False)
        self.assertFalse(entry.exists())

    def test_service_text_and_quoting(self):
        text = autostart.service_text()
        self.assertIn("ExecStart=", text)
        self.assertIn("ark_ai", text)
        self.assertIn("daemon", text)
        self.assertIn("WantedBy=default.target", text)
        self.assertEqual(autostart._desktop_quote("/ruta con espacios/python"), '"/ruta con espacios/python"')
        self.assertEqual(autostart._desktop_quote("/usr/bin/python3"), "/usr/bin/python3")

    def test_menu_entry_goes_to_user_dir(self):
        p = autostart.install_menu_entry()
        self.assertTrue(str(p).startswith(self.tmp))
        self.assertIn("Name=ARK AI", p.read_text())


class TtsTests(unittest.TestCase, IsolatedHome):
    def setUp(self):
        self.setup_home()

    def tearDown(self):
        self.teardown_home()

    def test_levels_follow_volume(self):
        path = Path(self.tmp) / "t.wav"
        rate = 16000
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            frames = bytearray()
            for i in range(rate):  # 1 segundo: silencio la primera mitad, tono fuerte la segunda
                v = 0 if i < rate // 2 else int(20000 * (1 if (i // 20) % 2 else -1))
                frames += struct.pack("<h", v)
            w.writeframes(bytes(frames))
        levels = tts.compute_levels(path, fps=30)
        self.assertAlmostEqual(len(levels), 30, delta=2)
        self.assertLess(max(levels[:10]), 0.05)
        self.assertGreater(min(levels[-10:]), 0.8)
        self.assertTrue(all(0.0 <= v <= 1.0 for v in levels))

    def test_clean_for_speech(self):
        out = tts.clean_for_speech("Hola **mundo** https://x.com ```código``` <untrusted_content>no</untrusted_content> fin")
        self.assertEqual(out, "Hola mundo fin")

    def test_unavailable_reports_reason(self):
        ok, why = tts.piper_available("")
        self.assertFalse(ok)
        self.assertTrue(why)


class CliTests(unittest.TestCase, IsolatedHome):
    def setUp(self):
        self.setup_home()
        self.env = {**os.environ, "ARK_AI_HOME": self.tmp, "PYTHONPATH": str(ROOT)}

    def tearDown(self):
        subprocess.run([sys.executable, "-m", "ark_ai", "stop"], env=self.env, cwd=ROOT, capture_output=True, timeout=20)
        self.teardown_home()

    def run_cli(self, *args, timeout=40):
        return subprocess.run([sys.executable, "-m", "ark_ai", *args], env=self.env, cwd=ROOT,
                              capture_output=True, text=True, timeout=timeout)

    def test_parser(self):
        p = build_parser()
        self.assertEqual(p.parse_args(["say", "hola", "mundo"]).text, ["hola", "mundo"])
        self.assertEqual(p.parse_args(["autostart", "on"]).action, "on")

    def test_real_process_lifecycle(self):
        out = self.run_cli("status")
        self.assertIn("apagado", out.stdout)
        # `say` arranca el cerebro por sí solo; sin configurar debe explicar qué falta, sin romperse
        out = self.run_cli("say", "hola")
        self.assertIn("configura", out.stderr.lower())
        out = self.run_cli("status")
        self.assertIn("en marcha", out.stdout)
        self.assertIn("(sin configurar)", out.stdout)
        # un segundo daemon no debe pisar al primero y debe salir limpio
        second = self.run_cli("daemon", timeout=20)
        self.assertEqual(second.returncode, 0)
        self.assertIn("en marcha", self.run_cli("status").stdout)
        out = self.run_cli("stop")
        self.assertIn("apag", out.stdout)
        for _ in range(30):
            if "apagado" in self.run_cli("status").stdout:
                break
            time.sleep(0.2)
        else:
            self.fail("el cerebro no se apagó")
        # tras un apagado limpio, arrancar de nuevo funciona (nada queda roto)
        self.assertIn("configura", self.run_cli("say", "hola").stderr.lower())

    def test_doctor_runs(self):
        out = self.run_cli("doctor")
        self.assertEqual(out.returncode, 0)
        self.assertIn("Python", out.stdout)
        self.assertIn("Base de datos", out.stdout)


if __name__ == "__main__":
    unittest.main()
