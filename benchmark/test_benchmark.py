[Reading 119 lines from start (total: 119 lines, 0 remaining)]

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

    def test_deep_summary_root_preserves_early_checkpoint(self):
        from eidrum.server import Server
        from eidrum.provider import OllamaProvider
        from eidrum.recall import keywords
        from eidrum.summaries import advance_summary, summary_status, recall_summaries, summary_lines
        with tempfile.TemporaryDirectory() as folder:
            server = Server(Path(folder) / "memory.sqlite", OllamaProvider())
            try:
                server.summaries.close()
                server.semantic.close()
                project = server.store.save_project("Long history")["id"]
                chat = server.store.create(model="mock:8b", project_id=project)
                for i in range(1024):
                    if i == 5:
                        content = '\u0420\u0435\u0448\u0435\u043d\u0438\u0435: \u043f\u043e\u0441\u043b\u0435 \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0438 \u043d\u0430\u043a\u043e\u043f\u0438\u0442\u0435\u043b\u044f \u0432\u044b\u0431\u0440\u0430\u043d \u0440\u0435\u0437\u0435\u0440\u0432\u043d\u044b\u0439 \u043f\u0443\u0442\u044c \u0447\u0435\u0440\u0435\u0437 \u0437\u0435\u0440\u043a\u0430\u043b\u043e XENON-314.'
                    else:
                        content = f'\u0410\u0440\u0445\u0438\u0432\u043d\u0430\u044f \u0437\u0430\u043f\u0438\u0441\u044c {i}: \u043e\u0431\u044b\u0447\u043d\u0430\u044f \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0430, \u043e\u0431\u0441\u0443\u0436\u0434\u0435\u043d\u0438\u0435 \u043f\u0440\u043e\u0435\u043a\u0442\u0430.'
                    server.store.append(chat["id"], "user", content)
                while advance_summary(server.store):
                    pass
                status = summary_status(server.store)
                recent = server.store.recent_messages(chat["id"], 16)
                before_id = min(item["id"] for item in recent)
                nodes = recall_summaries(server.store, chat, before_id, [])
                prompt = '\u0413\u0434\u0435 \u043c\u044b \u043e\u0441\u0442\u0430\u043d\u043e\u0432\u0438\u043b\u0438\u0441\u044c? \u041d\u0430\u0437\u043e\u0432\u0438 \u043a\u043e\u0434 \u0430\u043b\u044c\u0442\u0435\u0440\u043d\u0430\u0442\u0438\u0432\u043d\u043e\u0433\u043e \u0432\u0430\u0440\u0438\u0430\u043d\u0442\u0430.'
                recent_ids = {item["id"] for item in recent}
                lines, sources = summary_lines(nodes, keywords(prompt), 1400, raw_ids=recent_ids)
                self.assertEqual(status["covered"], 1024)
                self.assertGreaterEqual(status["max_level"], 3)
                self.assertIn("XENON-314", "\n".join(lines))
                self.assertFalse(any(item["message_id"] in recent_ids for item in sources))
            finally:
                server.server_close()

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

[executed on device: Dude (017d8407-7354-481f-a185-f732abc610b9)]