import json
import unittest
from unittest.mock import patch

from eidrum.provider import OllamaProvider


class FakeResponse:
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def __iter__(self):
        yield (json.dumps({"message": {"content": "ok"}, "done": True}) + "\n").encode()


class ProviderRuntimeTests(unittest.TestCase):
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
        self.assertEqual(chunks[-1]["message"]["content"], "ok")


if __name__ == "__main__":
    unittest.main()
