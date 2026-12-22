"""Offline smoke test: simulates Ollama over localhost. No real model required."""
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import benchmark


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, body):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def do_GET(self):
        if self.path == "/api/tags":
            self.send(json.dumps({"models": [{"name": "mock:8b"}]}))
        elif self.path == "/api/ps":
            self.send(json.dumps({"models": [{"name": "mock:8b", "size": 1000, "size_vram": 900}]}))
        else:
            self.send_error(404)

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not request.get("stream"):
            self.send(json.dumps({"done": True}))
            return
        objects = [
            {"message": {"content": "hello"}, "done": False},
            {"message": {"content": ""}, "done": True, "eval_count": 2,
             "eval_duration": 1_000_000_000, "done_reason": "stop"},
        ]
        self.send("\n".join(map(json.dumps, objects)) + "\n")


class TestBenchmark(unittest.TestCase):
    def test_associative_memory_fixture(self):
        from memory_recall import run
        data=run(64)
        self.assertEqual(data["labeled_targets"],7)
        self.assertEqual(data["raw_hits"],3)
        self.assertEqual(data["expanded_hits"],7)
        self.assertTrue(all(c["expanded_results"]==c["expanded_hits"] for c in data["cases"]))

    def test_scoring(self):
        self.assertTrue(benchmark.score("hello", "HELLO"))
        self.assertFalse(benchmark.score("38", "39"))
        self.assertTrue(benchmark.score({"active": True}, '{"active":true}'))
        self.assertIsNone(benchmark.score(None, "anything"))

    def test_local_api_and_report(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        original = benchmark.BASE
        benchmark.BASE = f"http://127.0.0.1:{server.server_port}"
        try:
            self.assertEqual(benchmark.http_json("/api/tags")["models"][0]["name"], "mock:8b")
            result = benchmark.chat("mock:8b", [{"role": "user", "content": "test"}], 4096, 512, "5m")
            self.assertEqual(result["answer"], "hello")
            self.assertEqual(result["tokens_per_s"], 2)
            result.update(benchmark.loaded_memory("mock:8b"))
            self.assertEqual(result["loaded_vram_bytes"], 900)
            result.update({"model": "mock:8b", "case": "logic", "category": "logic", "auto_pass": True})
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder)
                benchmark.save([result], path, {"context": 4096})
                self.assertEqual(json.loads((path / "results.json").read_text(encoding="utf-8"))["results"][0]["answer"], "hello")
                self.assertTrue((path / "results.csv").is_file())
                self.assertIn("1/1", (path / "summary.md").read_text(encoding="utf-8"))
            benchmark.unload("mock:8b")
        finally:
            benchmark.BASE = original
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
