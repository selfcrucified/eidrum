import json
import io
import unittest
from unittest.mock import patch

from eidrum.provider import OllamaProvider


class FakeResponse:
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def __iter__(self):
        yield (json.dumps({"message": {"content": "ok"}, "done": True}) + "\n").encode()


class ProviderRuntimeTests(unittest.TestCase):
    def test_loaded_models_uses_local_process_metadata_and_unknown_fallback(self):
        provider = OllamaProvider()
        calls = []
        def fake_open(path, payload=None, timeout=300):
            calls.append((path,payload,timeout))
            return io.BytesIO(json.dumps({"models":[{"name":"base:8b"},{"model":"other:3b"}]}).encode())
        provider._open = fake_open
        self.assertEqual(provider.loaded_models(), {"base:8b","other:3b"})
        self.assertEqual(calls, [("/api/ps",None,3)])
        provider._open = lambda *a, **k: io.BytesIO(b'{"models":[]}')
        self.assertEqual(provider.loaded_models(), set())
        provider._open = lambda *a, **k: io.BytesIO(b'{"models":[{}]}')
        self.assertIsNone(provider.loaded_models())
        with patch.object(provider, "_open", side_effect=OSError("offline")):
            self.assertIsNone(provider.loaded_models())
    def test_default_keep_alive_is_ten_minutes(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(OllamaProvider().keep_alive, "10m")

    def test_keep_alive_can_be_overridden(self):
        with patch.dict("os.environ", {"EIDRUM_OLLAMA_KEEP_ALIVE": "0"}):
            self.assertEqual(OllamaProvider().keep_alive, "0")

    def test_chat_stream_sends_keep_alive(self):
        provider = OllamaProvider(keep_alive="12m")
        captured = {}
        def fake_open(request, timeout=300):
            captured["payload"] = json.loads(request.data)
            return FakeResponse()
        provider.opener.open = fake_open
        chunks = list(provider.stream("local:8b", [{"role": "user", "content": "hi"}]))
        self.assertEqual(captured["payload"]["keep_alive"], "12m")
        self.assertFalse(captured["payload"]["think"])
        self.assertNotIn("format", captured["payload"])
        self.assertNotIn("options", captured["payload"])
        self.assertEqual(chunks[-1]["message"]["content"], "ok")

    def test_native_thinking_requires_reported_capability_and_bounds_request(self):
        provider = OllamaProvider()
        calls = []
        def fake_open(path, payload=None, timeout=300):
            calls.append((path,payload,timeout))
            if path == "/api/show":
                return io.BytesIO(b'{"capabilities":["completion","thinking"]}')
            return FakeResponse()
        provider._open = fake_open
        self.assertTrue(provider.supports_thinking("local:8b"))
        self.assertEqual(calls[-1],("/api/show",{"model":"local:8b"},5))
        list(provider.stream_thinking("local:8b",[{"role":"user","content":"hi"}],1024))
        payload=calls[-1][1]
        self.assertIs(payload["think"],True)
        self.assertEqual(payload["options"],{"num_predict":1024,"temperature":0})
        self.assertNotIn("tools",payload)
        self.assertNotIn("format",payload)
        for data, expected in ((b'{"capabilities":["completion"]}',False),
                               (b'{"capabilities":"thinking"}',None),(b'{}',None),
                               (b'{"thinking":{"values":[false,true]}}',True),
                               (b'{"thinking":{"values":["low","medium","high"]},"capabilities":["thinking"]}',False),
                               (b'{"thinking":{"values":[false]},"capabilities":["thinking"]}',False),
                               (b'{"thinking":{"values":[true]}}',False),
                               (b'{"thinking":{"values":[1,0]}}',None)):
            provider._open=lambda *a, **k: io.BytesIO(data)
            self.assertIs(provider.supports_thinking("local:8b"),expected)
        with self.assertRaises(ValueError):
            provider.stream_thinking("local:8b",[],2049)

    def test_factual_stream_low_variance_only_for_focused_turns(self):
        provider = OllamaProvider()
        captured = []
        def fake_open(path, payload, timeout=300):
            captured.append(payload)
            return FakeResponse()
        provider._open = fake_open
        list(provider.stream_factual("local:8b", [{"role":"user","content":"fact"}]))
        self.assertEqual(captured[0]["options"], {"temperature":0,"num_predict":384})
        self.assertFalse(captured[0]["think"])
        list(provider.stream("local:8b", [{"role":"user","content":"chat"}]))
        self.assertNotIn("options",captured[1])
        list(provider.stream_factual("huihui_ai/qwen3-abliterated:8b",[{"role":"user","content":"fact"}]))
        self.assertEqual(captured[2]["options"],{"temperature":0,"num_predict":384,"repeat_penalty":1.18,"repeat_last_n":128})
        list(provider.stream_factual("dolphin3:8b",[{"role":"user","content":"fact"}]))
        self.assertEqual(captured[3]["options"],{"temperature":0,"num_predict":384})
        list(provider.stream("huihui_ai/qwen3-abliterated:8b",[{"role":"user","content":"chat"}]))
        self.assertNotIn("options",captured[4])

    def test_structured_stream_is_single_constrained_request(self):
        provider = OllamaProvider()
        captured = []
        def fake_open(path, payload, timeout=300):
            captured.append((path,payload))
            return FakeResponse()
        provider._open = fake_open
        schema = {"type":"object","properties":{"answer":{"type":"number"}}}
        list(provider.stream_structured("local:8b", [{"role":"user","content":"hi"}], schema))
        self.assertEqual(len(captured),1)
        self.assertEqual(captured[0][0],"/api/chat")
        payload=captured[0][1]
        self.assertEqual(payload["format"],schema)
        self.assertEqual(payload["options"],{"temperature":0,"num_predict":512})
        self.assertNotIn("tools",payload)


if __name__ == "__main__":
    unittest.main()
