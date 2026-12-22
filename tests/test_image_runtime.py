import json
import unittest
from unittest.mock import patch

from eidrum import image


def payload(models):
    return json.dumps({"models": models}).encode("utf-8")


class ImageRuntimeTests(unittest.TestCase):
    def test_no_loaded_ollama_models_needs_no_unload(self):
        with patch.object(image, "_request_ollama", side_effect=[payload([]), payload([])]) as request:
            image._unload_ollama_models()
        self.assertEqual(request.call_count, 2)

    def test_unloads_every_model_and_verifies_empty_vram_list(self):
        responses = [payload([{"name": "chat:8b"}, {"name": "vision:3b"}]), b"{}", b"{}", payload([])]
        with patch.object(image, "_request_ollama", side_effect=responses) as request:
            image._unload_ollama_models()
        self.assertEqual(request.call_count, 4)
        self.assertEqual(request.call_args_list[1].args[0], "/api/generate")
        self.assertEqual(request.call_args_list[1].args[1]["keep_alive"], 0)
        self.assertEqual(request.call_args_list[2].args[1]["model"], "vision:3b")

    def test_fails_closed_when_ollama_cannot_be_checked(self):
        with patch.object(image, "_request_ollama", side_effect=OSError("offline")):
            with self.assertRaises(RuntimeError):
                image._unload_ollama_models()

    def test_fails_closed_when_model_cannot_be_unloaded(self):
        with patch.object(image, "_request_ollama", side_effect=[payload([{"name": "chat:8b"}]), OSError("busy")]):
            with self.assertRaises(RuntimeError):
                image._unload_ollama_models()

    def test_fails_closed_if_model_remains_resident(self):
        with patch.object(image, "_request_ollama", side_effect=[payload([{"name": "chat:8b"}]), b"{}", payload([{"name": "chat:8b"}])]), \
             patch.object(image.time, "sleep"), patch.object(image.time, "monotonic", side_effect=[0, 11]):
            with self.assertRaises(RuntimeError):
                image._unload_ollama_models()


if __name__ == "__main__":
    unittest.main()
