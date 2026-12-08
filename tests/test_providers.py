import json
import unittest

from ark_ai.net import transport
from ark_ai.providers import ollama
from ark_ai.providers.anthropic import AnthropicProvider
from ark_ai.providers.base import (
    ProviderError, TextDelta, ToolCall, ToolCallEvent, ToolSpec, UsageEvent,
)
from ark_ai.providers.openai_compat import OpenAICompat
from ark_ai.providers.registry import build_provider
from ark_ai.security.secrets import MemorySecretStore
from tests.helpers import FakeServer, no_sleep, sse

TOOLS = [ToolSpec("read_file", "lee", {"type": "object", "properties": {"path": {"type": "string"}}})]


async def collect(agen):
    return [e async for e in agen]


class OpenAITests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._sleep = transport.SLEEP
        transport.SLEEP = no_sleep

    def tearDown(self):
        transport.SLEEP = self._sleep

    async def test_stream_text_tools_usage(self):
        body = sse(
            {"choices": [{"delta": {"content": "Ho"}}]},
            {"choices": [{"delta": {"content": "la"}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "read_file", "arguments": "{\"pa"}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "th\":\"/x\"}"}}]}}]},
            {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}},
            "[DONE]")
        srv = FakeServer(lambda *a: (200, {"Content-Type": "text/event-stream"}, body))
        try:
            p = OpenAICompat("openai", "OpenAI", srv.url, "sk-test", include_usage=True)
            evs = await collect(p.stream(model="m", system="sys", messages=[{"role": "user", "content": "hi"}], tools=TOOLS))
        finally:
            srv.close()
        self.assertEqual([e.text for e in evs if isinstance(e, TextDelta)], ["Ho", "la"])
        call = [e for e in evs if isinstance(e, ToolCallEvent)][0].call
        self.assertEqual((call.id, call.name, call.arguments), ("c1", "read_file", {"path": "/x"}))
        usage = [e for e in evs if isinstance(e, UsageEvent)][0]
        self.assertEqual((usage.input_tokens, usage.output_tokens), (10, 5))
        req = srv.requests[0]
        self.assertEqual(req["path"], "/chat/completions")
        self.assertEqual(req["headers"]["Authorization"], "Bearer sk-test")
        payload = json.loads(req["body"])
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["messages"][0], {"role": "system", "content": "sys"})
        self.assertEqual(payload["tools"][0]["function"]["name"], "read_file")
        self.assertEqual(payload["stream_options"], {"include_usage": True})

    async def test_tool_result_messages_are_converted(self):
        srv = FakeServer(lambda *a: (200, {}, sse("[DONE]")))
        try:
            p = OpenAICompat("openai", "OpenAI", srv.url, "k")
            msgs = [{"role": "user", "content": "q"},
                    {"role": "assistant", "content": "", "tool_calls": [ToolCall("c1", "read_file", {"path": "a"})]},
                    {"role": "tool", "tool_call_id": "c1", "name": "read_file", "content": "datos"}]
            await collect(p.stream(model="m", system="s", messages=msgs))
        finally:
            srv.close()
        sent = json.loads(srv.requests[0]["body"])["messages"]
        self.assertEqual(sent[2]["tool_calls"][0]["function"]["arguments"], '{"path": "a"}')
        self.assertEqual(sent[3], {"role": "tool", "tool_call_id": "c1", "content": "datos"})

    async def test_errors_are_classified(self):
        cases = [(401, b'{"error":{"message":"bad key"}}', "auth"),
                 (429, b'{"error":{"code":"insufficient_quota","message":"You exceeded your current quota"}}', "quota"),
                 (402, b"{}", "quota"), (404, b"{}", "model"), (400, b'{"error":{"message":"nope"}}', "bad_request")]
        for status, body, kind in cases:
            srv = FakeServer(lambda *a, s=status, b=body: (s, {"Content-Type": "application/json"}, b))
            try:
                p = OpenAICompat("openai", "OpenAI", srv.url, "k")
                with self.assertRaises(ProviderError) as cm:
                    await collect(p.stream(model="m", system="s", messages=[{"role": "user", "content": "x"}]))
            finally:
                srv.close()
            self.assertEqual(cm.exception.kind, kind, (status, kind))
            self.assertEqual(len(srv.requests), 1)  # no se reintentan los errores definitivos

    async def test_rate_limit_retries_then_succeeds(self):
        state = {"n": 0}

        def responder(*a):
            state["n"] += 1
            if state["n"] < 3:
                return 429, {"Retry-After": "1"}, b'{"error":{"message":"slow down"}}'
            return 200, {}, sse({"choices": [{"delta": {"content": "ok"}}]}, "[DONE]")

        srv = FakeServer(responder)
        try:
            p = OpenAICompat("openai", "OpenAI", srv.url, "k")
            evs = await collect(p.stream(model="m", system="s", messages=[{"role": "user", "content": "x"}]))
        finally:
            srv.close()
        self.assertEqual(state["n"], 3)
        self.assertEqual(evs[0].text, "ok")

    async def test_server_error_gives_up_after_retries(self):
        srv = FakeServer(lambda *a: (503, {}, b"{}"))
        try:
            p = OpenAICompat("openai", "OpenAI", srv.url, "k")
            with self.assertRaises(ProviderError) as cm:
                await collect(p.stream(model="m", system="s", messages=[{"role": "user", "content": "x"}]))
        finally:
            srv.close()
        self.assertEqual(cm.exception.kind, "server")
        self.assertEqual(len(srv.requests), 4)  # 1 intento + 3 reintentos

    async def test_network_error(self):
        p = OpenAICompat("ollama", "Ollama", "http://127.0.0.1:1/v1")
        with self.assertRaises(ProviderError) as cm:
            await collect(p.stream(model="m", system="s", messages=[{"role": "user", "content": "x"}]))
        self.assertEqual(cm.exception.kind, "network")

    async def test_model_without_tools_support_retries_without_tools(self):
        def responder(m, path, h, body):
            if "tools" in json.loads(body):
                return 400, {}, b'{"error":{"message":"registry.ollama.ai/x does not support tools"}}'
            return 200, {}, sse({"choices": [{"delta": {"content": "sin herramientas"}}]}, "[DONE]")

        srv = FakeServer(responder)
        try:
            p = OpenAICompat("ollama", "Ollama", srv.url)
            evs = await collect(p.stream(model="m", system="s", messages=[{"role": "user", "content": "x"}], tools=TOOLS))
        finally:
            srv.close()
        self.assertEqual(evs[0].text, "sin herramientas")
        self.assertEqual(len(srv.requests), 2)
        self.assertNotIn("Authorization", srv.requests[0]["headers"])

    async def test_list_models(self):
        srv = FakeServer(lambda *a: (200, {}, json.dumps({"data": [{"id": "models/gemini-x"}, {"id": "b"}]}).encode()))
        try:
            ids = await OpenAICompat("google", "Google", srv.url, "k").list_models()
        finally:
            srv.close()
        self.assertEqual(ids, ["b", "gemini-x"])

    async def test_closing_stream_early_does_not_hang(self):
        srv = FakeServer(lambda *a: (200, {}, sse({"choices": [{"delta": {"content": "a"}}]}) * 50))
        try:
            p = OpenAICompat("openai", "OpenAI", srv.url, "k")
            gen = p.stream(model="m", system="s", messages=[{"role": "user", "content": "x"}])
            first = await gen.__anext__()
            await gen.aclose()
        finally:
            srv.close()
        self.assertEqual(first.text, "a")


class AnthropicTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream(self):
        body = sse(
            {"type": "message_start", "message": {"usage": {"input_tokens": 21}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hola"}},
            {"type": "content_block_stop", "index": 0},
            {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "tu1", "name": "read_file"}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "{\"path\":"}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "\"/a\"}"}},
            {"type": "content_block_stop", "index": 1},
            {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 9}},
            {"type": "message_stop"})
        srv = FakeServer(lambda *a: (200, {}, body))
        try:
            p = AnthropicProvider("sk-ant-test", srv.url)
            msgs = [{"role": "user", "content": "hola"},
                    {"role": "assistant", "content": "", "tool_calls": [ToolCall("a", "read_file", {"path": "1"}), ToolCall("b", "read_file", {"path": "2"})]},
                    {"role": "tool", "tool_call_id": "a", "name": "read_file", "content": "uno"},
                    {"role": "tool", "tool_call_id": "b", "name": "read_file", "content": "dos"}]
            evs = await collect(p.stream(model="claude-x", system="sys", messages=msgs, tools=TOOLS))
        finally:
            srv.close()
        self.assertEqual([e.text for e in evs if isinstance(e, TextDelta)], ["Hola"])
        call = [e for e in evs if isinstance(e, ToolCallEvent)][0].call
        self.assertEqual((call.id, call.arguments), ("tu1", {"path": "/a"}))
        usage = [e for e in evs if isinstance(e, UsageEvent)][0]
        self.assertEqual((usage.input_tokens, usage.output_tokens), (21, 9))
        req = srv.requests[0]
        self.assertEqual(req["path"], "/v1/messages")
        self.assertEqual(req["headers"]["x-api-key"], "sk-ant-test")
        self.assertIn("anthropic-version", {k.lower() for k in req["headers"]})
        payload = json.loads(req["body"])
        self.assertEqual(payload["system"], "sys")
        self.assertEqual(payload["tools"][0]["input_schema"]["type"], "object")
        # los dos resultados de herramientas viajan juntos en UN mensaje de usuario
        self.assertEqual(payload["messages"][-1]["role"], "user")
        self.assertEqual([b["tool_use_id"] for b in payload["messages"][-1]["content"]], ["a", "b"])
        self.assertEqual(payload["messages"][1]["content"][0]["type"], "tool_use")

    async def test_credit_error_and_models(self):
        srv = FakeServer(lambda *a: (400, {}, b'{"error":{"message":"Your credit balance is too low to access the API"}}'))
        try:
            with self.assertRaises(ProviderError) as cm:
                await collect(AnthropicProvider("k", srv.url).stream(model="m", system="s", messages=[{"role": "user", "content": "x"}]))
        finally:
            srv.close()
        self.assertEqual(cm.exception.kind, "quota")
        srv = FakeServer(lambda *a: (200, {}, json.dumps({"data": [{"id": "claude-b"}, {"id": "claude-a"}]}).encode()))
        try:
            self.assertEqual(await AnthropicProvider("k", srv.url).list_models(), ["claude-a", "claude-b"])
        finally:
            srv.close()


class RegistryAndOllamaTests(unittest.IsolatedAsyncioTestCase):
    def test_registry(self):
        s = {"base_urls": {"ollama": "http://127.0.0.1:11434", "custom": ""}}
        store = MemorySecretStore()
        with self.assertRaises(ProviderError):
            build_provider("openai", s, store)  # falta la clave
        store.set("api_key:openai", "sk-aaaaaaaaaa")
        store.set("api_key:anthropic", "sk-ant-aaaaaaaaaa")
        store.set("api_key:google", "gkey-aaaaaaaaaa")
        store.set("api_key:xai", "xai-aaaaaaaaaaaaaaaa")
        self.assertIsInstance(build_provider("anthropic", s, store), AnthropicProvider)
        self.assertEqual(build_provider("openai", s, store).base_url, "https://api.openai.com/v1")
        self.assertIn("generativelanguage", build_provider("google", s, store).base_url)
        self.assertEqual(build_provider("xai", s, store).base_url, "https://api.x.ai/v1")
        self.assertEqual(build_provider("ollama", s, store).base_url, "http://127.0.0.1:11434/v1")
        with self.assertRaises(ProviderError):
            build_provider("", s, store)

    async def test_ollama_detection(self):
        def responder(method, path, h, body):
            if path == "/api/tags":
                return 200, {}, json.dumps({"models": [
                    {"name": "llama3.2:3b", "size": 2_000_000_000, "details": {"family": "llama", "parameter_size": "3B", "quantization_level": "Q4"}},
                    {"name": "llava:7b", "size": 4_700_000_000, "details": {}}]}).encode()
            if path == "/api/show":
                name = json.loads(body)["model"]
                return 200, {}, json.dumps({"capabilities": ["completion", "vision"] if "llava" in name else ["completion"]}).encode()
            return 404, {}, b""

        srv = FakeServer(responder)
        try:
            det = await ollama.detect(srv.url)
        finally:
            srv.close()
        self.assertTrue(det["running"])
        by = {m["name"]: m for m in det["models"]}
        self.assertFalse(by["llama3.2:3b"]["vision"])
        self.assertTrue(by["llava:7b"]["vision"])
        self.assertEqual(by["llama3.2:3b"]["parameters"], "3B")

    async def test_ollama_down(self):
        det = await ollama.detect("http://127.0.0.1:1")
        self.assertFalse(det["running"])
        self.assertTrue(det["hint"])

    def test_fit_advice(self):
        self.assertIn("Cabe", ollama.fit_advice(2_000_000_000, 4096))
        self.assertIn("RAM", ollama.fit_advice(7_000_000_000, 4096))
        self.assertIn("No pude", ollama.fit_advice(1, None))


if __name__ == "__main__":
    unittest.main()
