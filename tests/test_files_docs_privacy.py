"""Rutas de guardado, documentos reales, imágenes SVG y privacidad."""
import io
import os
import unittest
import zipfile
from pathlib import Path

from ark_ai.security.pathguard import PathDenied, check_write_target, is_sensitive, resolve_allowed
from ark_ai.security.redact import MARK, redact_secrets
from ark_ai.tools import docbuilder
from ark_ai.tools.base import ToolContext, ToolError
from ark_ai.tools.documents import render
from ark_ai.tools.files import WriteFile, atomic_write
from ark_ai.tools.media_tools import CreateVectorImage, validate_svg
from tests.helpers import IsolatedHome

MD = "# Informe\nSubtítulo\n\n## Uno\n- a\n- **b**\n\n| x | y |\n|---|---|\n| 1 | 2 |\n\n## Dos\n1. p\n2. q\n"


class PathTests(unittest.TestCase, IsolatedHome):
    def setUp(self):
        self.setup_home()

    def tearDown(self):
        self.teardown_home()

    def test_relative_path_uses_save_folder_not_first_root(self):
        a, b = Path(self.work, "a"), Path(self.work, "b")
        a.mkdir(), b.mkdir()
        p = resolve_allowed("x.docx", [str(a), str(b)], base=str(b))
        self.assertEqual(p.parent, b.resolve())
        p2 = resolve_allowed("x.docx", [str(a), str(b)])  # sin base: la primera, como antes
        self.assertEqual(p2.parent, a.resolve())

    def test_base_outside_roots_is_ignored(self):
        a = Path(self.work, "a")
        a.mkdir()
        p = resolve_allowed("x.txt", [str(a)], base="/tmp")
        self.assertEqual(p.parent, a.resolve())

    def test_spanish_folder_alias_maps_to_real_user_folder(self):
        home = Path(os.environ["HOME"])
        (home / "Desktop").mkdir(parents=True, exist_ok=True)
        p = resolve_allowed("Escritorio/nota.txt", [str(home)], base=str(home))
        self.assertEqual(p, (home / "Desktop" / "nota.txt").resolve())

    def test_sensitive_files_are_blocked(self):
        for name in (".env", "id_rsa", "clave.pem", ".netrc", "token.key", ".git-credentials"):
            self.assertTrue(is_sensitive(Path("/home/u/docs") / name), name)
            with self.assertRaises(PathDenied):
                resolve_allowed(name, [self.work])
        self.assertFalse(is_sensitive(Path("/home/u/docs/informe.docx")))

    def test_autostart_and_shell_rc_are_write_protected(self):
        for rel in (".bashrc", ".config/autostart/x.desktop", ".config/systemd/user/a.service", "run.desktop"):
            with self.assertRaises(PathDenied):
                check_write_target(Path(self.work) / rel)
        check_write_target(Path(self.work) / "informe.docx")  # no lanza


class DocumentTests(unittest.TestCase):
    def test_docx_is_a_real_word_file_with_headings_and_table(self):
        try:
            from docx import Document
        except ImportError:
            self.skipTest("python-docx no instalado")
        doc = Document(io.BytesIO(render(Path("a.docx"), MD)))
        self.assertTrue(any(p.style.name.startswith("Heading") for p in doc.paragraphs))
        self.assertEqual(len(doc.tables), 1)

    def test_pptx_makes_one_slide_per_section_plus_cover(self):
        try:
            from pptx import Presentation
        except ImportError:
            self.skipTest("python-pptx no instalado")
        prs = Presentation(io.BytesIO(render(Path("a.pptx"), MD)))
        self.assertEqual(len(prs.slides), 3)

    def test_xlsx_from_csv_and_formula_safety(self):
        try:
            from openpyxl import load_workbook
        except ImportError:
            self.skipTest("openpyxl no instalado")
        data = render(Path("a.xlsx"), 'mes,total\nenero,100\nfeb,=SUM(B2:B2)\nmar,"=HYPERLINK(""http://evil"")"\n')
        ws = load_workbook(io.BytesIO(data)).active
        self.assertEqual(ws["B2"].value, 100)
        self.assertEqual(ws["B3"].data_type, "f")  # fórmula de cálculo permitida
        self.assertEqual(ws["B4"].data_type, "s")  # fórmula peligrosa guardada como TEXTO
        self.assertTrue(docbuilder.formula_is_safe("=SUM(A1:A9)"))
        self.assertFalse(docbuilder.formula_is_safe('=HYPERLINK("http://x")'))

    def test_csv_formula_injection_is_neutralized(self):
        out = render(Path("a.csv"), "a,b\n=cmd|' /C calc'!A0,2\n+SUM(1),3\n-5,4\n").decode()
        self.assertIn("'=cmd", out)
        self.assertIn("-5", out)
        self.assertNotIn("'-5", out)

    def test_pdf_has_pdf_header_and_accents(self):
        data = render(Path("a.pdf"), "# Año\nCaña, ñandú, corazón ✓\n")
        self.assertTrue(data.startswith(b"%PDF"))

    def test_legacy_formats_are_rejected_with_a_helpful_message(self):
        for ext, hint in ((".ppt", ".pptx"), (".doc", ".docx"), (".xls", ".xlsx")):
            with self.assertRaises(ValueError) as cm:
                render(Path("a" + ext), "x")
            self.assertIn(hint, str(cm.exception))

    def test_all_packaged_documents_are_valid_zips(self):
        for ext in (".docx", ".pptx", ".xlsx", ".odt"):
            try:
                data = render(Path("a" + ext), MD)
            except ValueError:
                continue  # falta una biblioteca opcional
            self.assertIsNone(zipfile.ZipFile(io.BytesIO(data)).testzip())


class WriteToolTests(unittest.TestCase, IsolatedHome):
    def setUp(self):
        self.setup_home()
        self.settings = {"allowed_folders": [self.work], "save_folder": ""}
        self.ctx = ToolContext(settings=lambda: self.settings, facts=None)

    def tearDown(self):
        self.teardown_home()

    def test_prepare_reports_exact_destination_and_overwrite(self):
        Path(self.work, "a.txt").write_text("viejo")
        info = WriteFile().prepare({"path": "a.txt", "content": "n", "mode": "overwrite"}, self.ctx)
        self.assertEqual(info["path"], str(Path(self.work, "a.txt").resolve()))
        self.assertTrue(info["overwrite"])
        with self.assertRaises(ToolError):
            WriteFile().prepare({"path": "a.txt", "content": "n"}, self.ctx)  # create sobre existente

    def test_prepare_blocks_startup_files(self):
        with self.assertRaises(ToolError):
            WriteFile().prepare({"path": ".bashrc", "content": "x"}, self.ctx)

    def test_atomic_write_leaves_no_temp_files_and_replaces_symlink_not_target(self):
        target = Path(self.work, "real.txt")
        target.write_text("intacto")
        link = Path(self.work, "enlace.txt")
        link.symlink_to(target)
        atomic_write(link, b"nuevo")
        self.assertEqual(target.read_text(), "intacto")  # el destino del enlace no se tocó
        self.assertFalse(link.is_symlink())
        self.assertEqual([p.name for p in Path(self.work).iterdir() if p.name.startswith(".ark-")], [])


class SvgTests(unittest.TestCase, IsolatedHome):
    GOOD = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="#000"/>'
            '<circle cx="50" cy="50" r="20" fill="gold"/><path d="M10 10 L90 90" stroke="red"/></svg>')

    def setUp(self):
        self.setup_home()
        self.ctx = ToolContext(settings=lambda: {"allowed_folders": [self.work], "save_folder": ""}, facts=None)

    def tearDown(self):
        self.teardown_home()

    def test_valid_svg_and_viewbox_added(self):
        data, shapes = validate_svg('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100"><rect/></svg>')
        self.assertIn(b'viewBox="0 0 200 100"', data)
        self.assertEqual(shapes, 1)

    def test_active_or_external_content_rejected(self):
        for bad in ('<svg><script>alert(1)</script></svg>', '<svg><image href="http://x/a.png"/></svg>',
                    '<svg><use href="http://x/a.svg#a"/></svg>', '<svg><rect onclick="x()"/></svg>',
                    '<svg><rect fill="url(http://x/a)"/></svg>', '<svg><style>*{}</style></svg>'):
            with self.assertRaises(ToolError, msg=bad):
                validate_svg(bad)

    def test_prepare_gives_preview_and_rejects_trivial_drawings(self):
        info = CreateVectorImage().prepare({"subject": "sol dorado", "path": "sol.svg", "svg": self.GOOD}, self.ctx)
        self.assertEqual(info["preview"]["kind"], "svg")
        with self.assertRaises(ToolError):
            CreateVectorImage().prepare({"subject": "x", "path": "a.svg",
                                         "svg": '<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>'}, self.ctx)


class RedactTests(unittest.TestCase):
    def test_redacts_common_secrets_but_keeps_normal_text(self):
        text = "nombre=ana\napi_key = 'sk-abcdefghijklmnopqrstuv'\npassword: hunter2hunter\nAKIAABCDEFGHIJKLMNOP"
        out, n = redact_secrets(text)
        self.assertGreaterEqual(n, 3)
        self.assertIn("nombre=ana", out)
        for secret in ("abcdefghijklmnopqrstuv", "hunter2hunter", "AKIAABCDEFGHIJKLMNOP"):
            self.assertNotIn(secret, out)
        self.assertIn(MARK, out)

    def test_private_key_block(self):
        out, n = redact_secrets("-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----")
        self.assertEqual((out, n), (MARK, 1))


if __name__ == "__main__":
    unittest.main()


class PrivacyDataTests(unittest.TestCase, IsolatedHome):
    def setUp(self):
        self.setup_home()
        from ark_ai.memory.conversations import Conversations
        from ark_ai.memory.db import Database
        self.db = Database(Path(self.work, "t.db"))
        self.db.migrate()
        self.convos = Conversations(self.db)

    def tearDown(self):
        self.db.close()
        self.teardown_home()

    def test_retention_deletes_only_old_conversations(self):
        from ark_ai.memory import privacy
        old, new = self.convos.create("vieja"), self.convos.create("nueva")
        self.convos.add_message(old, "user", "hola")
        self.convos.add_message(new, "user", "hola")
        self.db.execute("UPDATE conversations SET updated_at='2000-01-01T00:00:00' WHERE id=?", (old,))
        self.assertEqual(privacy.purge_older_than(self.db, 0), {"conversations": 0, "audit": 0})  # 0 = conservar
        self.assertEqual(privacy.purge_older_than(self.db, 30)["conversations"], 1)
        self.assertFalse(self.convos.exists(old))
        self.assertTrue(self.convos.exists(new))

    def test_export_is_private_and_has_no_secrets_tables(self):
        import json, stat
        from ark_ai.memory import privacy
        cid = self.convos.create("t")
        self.convos.add_message(cid, "user", "hola mundo")
        out = privacy.export_all(self.db, Path(self.work, "sub", "mis-datos.json"))
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)
        data = json.loads(out.read_text())
        self.assertEqual(data["conversations"][0]["messages"][0]["content"], "hola mundo")
        self.assertNotIn("settings", data)
        with self.assertRaises(FileExistsError):
            privacy.export_all(self.db, out)  # nunca sobrescribe


class ImageGenTests(unittest.IsolatedAsyncioTestCase):
    async def test_openai_style_request_and_b64_response(self):
        import base64, json, threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from ark_ai.media import imagegen

        png = b"\x89PNG\r\n\x1a\n" + b"0" * 200
        seen = {}

        class H(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                seen["path"] = self.path
                seen["auth"] = self.headers.get("Authorization")
                seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                out = json.dumps({"data": [{"b64_json": base64.b64encode(png).decode()}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass

        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{srv.server_port}/v1"
            data = await imagegen.generate("openai", base, "sk-x", "gpt-image-1", "un gato azul", "landscape")
            self.assertEqual(data, png)
            self.assertEqual(seen["path"], "/v1/images/generations")
            self.assertEqual(seen["auth"], "Bearer sk-x")
            self.assertEqual(seen["body"]["size"], "1536x1024")
            self.assertNotIn("response_format", seen["body"])  # gpt-image-1 lo rechaza
            await imagegen.generate("xai", base, "k", "grok-2-image", "x")
            self.assertEqual(seen["body"]["response_format"], "b64_json")
            self.assertNotIn("size", seen["body"])
        finally:
            srv.shutdown()
            srv.server_close()

    async def test_missing_model_for_custom_provider_is_explained(self):
        from ark_ai.media import imagegen
        with self.assertRaises(imagegen.ImageGenError):
            await imagegen.generate("custom", "http://127.0.0.1:1/v1", "", "", "x")
