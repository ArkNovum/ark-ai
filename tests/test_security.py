import asyncio
import os
import stat
import unittest
from pathlib import Path

from ark_ai.memory.db import Database
from ark_ai.net.fetch import FetchError, safe_fetch
from ark_ai.security.audit import Audit, redact
from ark_ai.security.netguard import BlockedAddress, check_url, resolve_public
from ark_ai.security.pathguard import PathDenied, resolve_allowed
from ark_ai.security.permissions import ConfirmationBroker
from ark_ai.security.secrets import EncryptedFileStore, SecretsError, SecretsLocked
from tests.helpers import FakeServer, IsolatedHome


class PathGuardTests(unittest.TestCase, IsolatedHome):
    def setUp(self):
        self.setup_home()
        self.root = os.path.join(self.work, "docs")
        os.makedirs(self.root)
        Path(self.root, "a.txt").write_text("hola")
        self.outside = os.path.join(self.tmp, "secreto.txt")
        Path(self.outside).write_text("top secret")

    def tearDown(self):
        self.teardown_home()

    def test_inside_ok_and_relative(self):
        self.assertEqual(resolve_allowed("a.txt", [self.root], must_exist=True), Path(os.path.realpath(self.root)) / "a.txt")

    def test_traversal_blocked(self):
        for bad in ("../secreto.txt", self.outside, "/etc/passwd", "sub/../../secreto.txt"):
            with self.assertRaises(PathDenied, msg=bad):
                resolve_allowed(bad, [self.root])

    def test_symlink_escape_blocked(self):
        os.symlink(self.outside, os.path.join(self.root, "enlace.txt"))
        with self.assertRaises(PathDenied):
            resolve_allowed("enlace.txt", [self.root])

    def test_sensitive_and_forbidden(self):
        os.makedirs(os.path.join(self.root, ".ssh"))
        with self.assertRaises(PathDenied):
            resolve_allowed(".ssh/id_rsa", [self.root])
        with self.assertRaises(PathDenied):
            resolve_allowed("a.txt", [self.root], forbidden=[Path(self.root)])

    def test_no_roots_and_bad_input(self):
        with self.assertRaises(PathDenied):
            resolve_allowed("a.txt", [])
        with self.assertRaises(PathDenied):
            resolve_allowed("a\x00b", [self.root])


class NetGuardTests(unittest.TestCase):
    def test_private_addresses_blocked(self):
        for host in ("127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "::1", "172.16.0.1",
                     "100.64.0.1", "::ffff:127.0.0.1", "0.0.0.0"):
            with self.assertRaises(BlockedAddress, msg=host):
                resolve_public(host, 80)
        self.assertEqual(resolve_public("93.184.216.34", 80), "93.184.216.34")

    def test_url_rules(self):
        for bad in ("file:///etc/passwd", "ftp://x.com", "http://u:p@x.com/", "http://x.com:22/", "http:///x"):
            with self.assertRaises(BlockedAddress, msg=bad):
                check_url(bad)
        self.assertEqual(check_url("https://example.com/a")[2], 443)

    def test_safe_fetch_blocks_localhost(self):
        with self.assertRaises(FetchError):
            safe_fetch("http://127.0.0.1:8080/")
        with self.assertRaises(FetchError):
            safe_fetch("http://localhost/")

    def test_safe_fetch_follows_redirects_and_revalidates(self):
        def responder(method, path, headers, body):
            if path == "/a":
                return 302, {"Location": "/b"}, b""
            if path == "/b":
                return 200, {"Content-Type": "text/plain"}, b"fin"
            if path == "/evil":
                return 302, {"Location": "http://blocked.test/"}, b""
            return 404, {}, b""

        srv = FakeServer(responder)
        try:
            def resolver(host, port):
                if host == "blocked.test":
                    raise BlockedAddress("bloqueada")
                return "127.0.0.1"

            r = safe_fetch(srv.url + "/a", resolver=resolver, allowed_ports=None)
            self.assertEqual((r.status, r.body), (200, b"fin"))
            with self.assertRaises(FetchError):
                safe_fetch(srv.url + "/evil", resolver=resolver, allowed_ports=None)
            big = safe_fetch(srv.url + "/b", resolver=resolver, allowed_ports=None, max_bytes=2)
            self.assertTrue(big.truncated)
        finally:
            srv.close()


class AuditAndSecretsTests(unittest.TestCase, IsolatedHome):
    def setUp(self):
        self.setup_home()

    def tearDown(self):
        self.teardown_home()

    def test_redact(self):
        text = "key sk-ant-abcdefghijklmnop1234 y xai-ABCDEFGHIJKLMNOP1234 y AIzaSyABCDEFGHIJKLMNOPQRST y password=hunter2"
        out = redact(text)
        for secret in ("abcdefghijklmnop1234", "ABCDEFGHIJKLMNOP1234", "AIzaSy", "hunter2"):
            self.assertNotIn(secret, out)

    def test_audit_never_stores_secrets(self):
        db = Database(":memory:")
        db.migrate()
        a = Audit(db)
        a.record("write_file", "write", "escribir con sk-abcdefghijklmnopqrstuv", "ok")
        self.assertNotIn("abcdefghijkl", a.recent()[0]["summary"])

    def test_encrypted_store(self):
        path = Path(self.tmp) / "s.enc"
        s = EncryptedFileStore(path)
        self.assertTrue(s.is_locked())
        with self.assertRaises(SecretsLocked):
            s.get("x")
        with self.assertRaises(SecretsError):
            s.unlock("corta")
        s.unlock("contraseña-larga-1")
        s.set("api_key:openai", "sk-TOPSECRET-1234567890")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertNotIn(b"TOPSECRET", path.read_bytes())
        s2 = EncryptedFileStore(path)
        with self.assertRaises(SecretsError):
            s2.unlock("contraseña-equivocada")
        s2.unlock("contraseña-larga-1")
        self.assertEqual(s2.get("api_key:openai"), "sk-TOPSECRET-1234567890")
        s2.wipe()
        self.assertFalse(path.exists())


class BrokerTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_clients_means_deny(self):
        b = ConfirmationBroker(lambda n, d: None, lambda: False)
        self.assertFalse(await b.ask("t", "write", "x"))

    async def test_allow_deny_and_timeout(self):
        events = []
        b = ConfirmationBroker(lambda n, d: events.append((n, d)), lambda: True, timeout=0.2)

        async def answer(allow):
            await asyncio.sleep(0.05)
            b.resolve(events[-1][1]["id"], allow)

        t = asyncio.create_task(answer(True))
        self.assertTrue(await b.ask("t", "write", "x"))
        await t
        t = asyncio.create_task(answer(False))
        self.assertFalse(await b.ask("t", "write", "x"))
        await t
        self.assertFalse(await b.ask("t", "write", "x"))  # nadie responde -> NO
        self.assertEqual(events[-1][0], "confirm_resolved")


if __name__ == "__main__":
    unittest.main()
