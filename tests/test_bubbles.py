"""Burbujas del chat y Ollama incluido (sin abrir ventanas)."""
import os
import stat
import tempfile
import unittest
from pathlib import Path

from tests import test_ui_smoke  # noqa: F401  (si no hay PySide6, instala las piezas simuladas)

from ark_ai.ui import bubbles


class FormatTextTests(unittest.TestCase):
    def test_escapes_html_and_scripts(self):
        out = bubbles.format_text('<script>alert(1)</script> & <b>x</b>')
        self.assertNotIn("<script>", out)
        self.assertIn("&lt;script&gt;", out)
        self.assertIn("&amp;", out)

    def test_bold_inline_code_and_newlines(self):
        out = bubbles.format_text("Hola **mundo** usa `ls -la`\nlínea dos")
        self.assertIn("<b>mundo</b>", out)
        self.assertIn("ls -la", out)
        self.assertIn("<br>", out)

    def test_bold_markers_inside_code_are_literal(self):
        out = bubbles.format_text("`a **b** c`")
        self.assertNotIn("<b>b</b>", out)

    def test_fenced_code_block_and_unclosed_fence_while_streaming(self):
        done = bubbles.format_text("Mira:\n```python\nprint('<hola>')\n```\nfin")
        self.assertIn("<pre", done)
        self.assertIn("&lt;hola&gt;", done)
        self.assertIn("fin", done)
        partial = bubbles.format_text("Mira:\n```python\nprint(1)")
        self.assertIn("<pre", partial)
        self.assertIn("print(1)", partial)

    def test_empty_message_shows_typing_indicator(self):
        self.assertEqual(bubbles.format_text(""), bubbles.TYPING_HTML)
        self.assertEqual(bubbles.format_text("  \n "), bubbles.TYPING_HTML)

    def test_items(self):
        user = bubbles.message_item("user", "TÚ", "hola")
        self.assertEqual(user["kind"], "user")
        self.assertEqual(bubbles.message_item("system", "", "x")["kind"], "notice")
        card = bubbles.file_item("/tmp/informe <1>.docx")
        self.assertIn("&lt;1&gt;", card["html"])
        self.assertIn("ark://open?p=", card["html"])
        self.assertNotIn("<1>", card["html"])


class BundledOllamaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.environ["ARK_AI_HOME"] = self.tmp.name
        self.addCleanup(os.environ.pop, "ARK_AI_HOME", None)

    def test_does_nothing_without_bundled_binary(self):
        from ark_ai.linux import ollama_local
        self.assertFalse(ollama_local.installed())
        self.assertFalse(ollama_local.ensure_running())

    def test_detects_executable_and_ignores_remote_hosts(self):
        from ark_ai.linux import ollama_local
        exe = ollama_local.binary()
        exe.parent.mkdir(parents=True)
        exe.write_text("#!/bin/sh\nexit 0\n")
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        self.assertTrue(ollama_local.installed())
        self.assertFalse(ollama_local.ensure_running("http://192.168.1.50:11434"))
        self.assertEqual(Path(ollama_local.models_dir()).name, "models")


if __name__ == "__main__":
    unittest.main()
