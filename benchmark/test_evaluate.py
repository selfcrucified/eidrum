"""Offline evaluation tests: scoring, streaming, route attribution, error denominators."""
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import evaluate


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, body):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def do_GET(self):
        if self.path == "/api/tags":
            self.send(json.dumps({"models": [{"name": "mock:8b", "digest": "mock"}]}))
        elif self.path == "/api/ps":
            self.send(json.dumps({"models": [{"name": "mock:8b", "size_vram": 1048576}]}))
        elif self.path == "/api/version":
            self.send('{"version":"mock"}')
        else:
            self.send_error(404)

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.payloads.append(payload)
        if not payload.get("stream"):
            self.send('{"done":true}')
            return
        content = "НЕТ"
        if payload["messages"][0]["content"].startswith("EIDRUM: формализация"):
            content = json.dumps({"status":"solve","steps":[{"op":"mul","args":["N1","N2"]},
                                 {"op":"percent_decrease","args":["S1","N3"]}]})
        frames = [
            {"message": {"content": content}, "done": False},
            {"message": {}, "done": True, "eval_count": 3, "prompt_eval_count": 10,
             "eval_duration": 1_000_000_000, "load_duration": 0, "done_reason": "stop"},
        ]
        self.send("\n".join(map(json.dumps, frames)) + "\n")


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.payloads = []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = patch.object(evaluate.EvaluationProvider, "BASE", f"http://127.0.0.1:{self.server.server_port}")
        self.base.start()

    def tearDown(self):
        self.base.stop()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_strict_json_and_citations(self):
        self.assertEqual(evaluate.check_answer('{"a":1}', {"a": True}), (False, True))
        self.assertEqual(evaluate.check_answer('{"a":true,"a":true}', {"a": True}), (False, True))
        self.assertEqual(evaluate.check_answer('{"a":true}', {"a": True}), (True, True))
        self.assertEqual(evaluate.check_answer("нет [E1]", "НЕТ"), (False, True))
        self.assertEqual(evaluate.check_answer("нет [E1]", "НЕТ", {"sources":[{"id":"E1"}]}), (True, True))
        self.assertEqual(evaluate.check_answer("НЕТ", "НЕТ", {"action_warnings":["tests"]}), (True, False))
        self.assertEqual(evaluate.check_answer("ёж", "Ёж", strict_case=True), (False, True))
        self.assertEqual(evaluate.check_answer("380.0", 380), (True, True))
        self.assertEqual(evaluate.check_answer("около 380", 380), (False, True))
        self.assertEqual(evaluate.check_answer(r"Вычисление. Ответ: $\boxed{380}$", 380), (True, True))
        self.assertEqual(evaluate.check_answer("380 было промежуточным результатом. Ответ: 381", 380), (False, True))
        self.assertEqual(evaluate.check_answer("Ответ: 380.0", 380), (True, True))

    def test_direct_and_real_application_http(self):
        provider = evaluate.EvaluationProvider(context=4096, max_tokens=256, seed=7)
        direct = evaluate.run_case(provider, "mock:8b", "logic", "logic", "Только НЕТ", "НЕТ", "direct")
        self.assertTrue(direct["pass"], direct)
        self.assertEqual(direct["model_calls"], 1)
        self.assertEqual(direct["tokens_per_s"], 3.0)
        self.assertEqual(direct["loaded_vram_mib"], 1.0)
        self.assertEqual(self.server.payloads[0]["options"], {"num_ctx":4096,"num_predict":256,"temperature":0.0,"seed":7})
        with patch.object(evaluate, "CORE", (("logic","logic","Только НЕТ","НЕТ"),
                                            ("math","math","Вычисли 7*8","56"))):
            results = list(evaluate.run_app(provider, "mock:8b", ("core",), 64, "auto", "auto"))
        self.assertTrue(all(r["pass"] for r in results), results)
        self.assertEqual(results[0]["model_calls"], 1)
        self.assertEqual(results[1]["model_calls"], 0)
        self.assertEqual(results[1]["route"], "calculate")
        self.assertEqual(results[1]["grounding"]["status"], "deterministic")

    def test_symbolic_core_replay_never_calls_model(self):
        names={"logic_sets","logic_conditional","math_word","math_exact","python_slice","reason_review"}
        subset=tuple(case for case in evaluate.CORE if case[0] in names)
        self.assertEqual(len(subset),6)
        provider=evaluate.EvaluationProvider()
        with patch.object(evaluate,"CORE",subset):
            rows=list(evaluate.run_app(provider,"mock:8b",("core",),64,"auto","auto"))
        self.assertEqual(len(rows),6)
        self.assertTrue(all(row["pass"] for row in rows),rows)
        self.assertTrue(all(row["model_calls"]==0 for row in rows))
        self.assertTrue(all(row["route"] in {"reasoning","calculate"} for row in rows))
        self.assertEqual(self.server.payloads,[])
        self.assertEqual(evaluate.summarize(rows)[0]["passed"],6)

    def test_formalization_suite_counts_plan_and_core_separately(self):
        provider=evaluate.EvaluationProvider()
        with patch.object(evaluate,"PLANS",(evaluate.PLANS[0],)):
            rows=list(evaluate.run_app(provider,"mock:8b",("plans",),64,"plan","auto"))
        self.assertEqual(len(rows),1)
        self.assertTrue(rows[0]["pass"],rows)
        self.assertEqual(rows[0]["route"],"formalize")
        self.assertEqual(rows[0]["plan_status"],"calculated")
        self.assertEqual(rows[0]["model_calls"],1)
        self.assertEqual(rows[0]["grounding"]["status"],"conditional_result")
        groups=evaluate.summarize(rows)
        self.assertEqual({g["category"] for g in groups},{"all","plan_math"})
        self.assertEqual(groups[0]["plans_calculated"],1)
        self.assertEqual(groups[0]["plans_correct"],1)
        self.assertEqual(evaluate.check_answer("2,25","2.25",numeric=True),(True,True))
        self.assertEqual(evaluate.check_answer("9/4","2.25",numeric=True),(True,True))
        self.assertEqual(evaluate.check_answer("примерно 2.25","2.25",numeric=True),(False,True))

    def test_resume_benchmark_requires_original_checkpoint_and_no_generation(self):
        provider=evaluate.EvaluationProvider()
        rows=list(evaluate.run_app(provider,"mock:8b",("memory",),64,"auto","auto"))
        row=next(r for r in rows if r["case"]=="resume")
        self.assertTrue(row["pass"],row)
        self.assertEqual(row["answer"],"ZETA-926")
        self.assertTrue(row["checkpoint_ok"])
        self.assertTrue(row["checkpoint_extract"])
        self.assertEqual(row["model_calls"],0)
        # Exact answer alone is insufficient if the checkpoint isn't sourced.
        def unsourced(prompt):
            yield {"type":"delta","text":"ZETA-926"}
            yield {"type":"done"}
        bad=evaluate.run_case(provider,"mock:8b","resume","memory","prompt","ZETA-926",
                              "eidrum",unsourced,{"checkpoint_id":42})
        self.assertTrue(bad["exact"])
        self.assertFalse(bad["checkpoint_ok"])
        self.assertFalse(bad["pass"])

    def test_errors_and_memory_checks_count_as_failures(self):
        provider = evaluate.EvaluationProvider()
        def invalid(prompt):
            yield {"type":"delta","text":"НЕТ"}  # No done event.
        failed = evaluate.run_case(provider,"mock:8b","x","logic","prompt","НЕТ","eidrum",invalid)
        self.assertIn("error",failed)
        self.assertFalse(failed["pass"])
        def memory(prompt):
            yield {"type":"delta","text":"НЕТ"}
            yield {"type":"done","recall_links":[]}
        missed = evaluate.run_case(provider,"mock:8b","y","memory","prompt","НЕТ","eidrum",memory,{"linked_id":37})
        self.assertFalse(missed["pass"])
        self.assertTrue(missed["exact"])
        groups = evaluate.summarize([failed, missed])
        self.assertEqual((groups[0]["passed"],groups[0]["total"],groups[0]["errors"]),(0,2,1))
        self.assertEqual(groups[1]["total"],1)  # comparable core excludes retrieval
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"report.json"
            evaluate.save_report(path, {"suite_version":"1"},[failed,missed])
            self.assertFalse(json.loads(path.read_text(encoding="utf-8"))["complete"])
            evaluate.save_report(path, {},[missed],complete=True)
            self.assertTrue(json.loads(path.read_text(encoding="utf-8"))["complete"])

    def test_cli_partial_and_final_report(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"report.json"
            with patch.object(evaluate, "CORE", (("logic","logic","Только НЕТ","НЕТ"),)):
                evaluate.main(["--models","mock:8b","--mode","direct","--suite","core","--output",str(path)])
            result=json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(result["complete"])
            self.assertEqual(result["settings"]["expected_rows"],1)
            self.assertEqual(result["summary"][0]["passed"],1)
            self.assertEqual(result["settings"]["models"]["mock:8b"]["digest"],"mock")
            self.assertEqual(len(result["results"]),1)
            self.assertFalse(any(x.get("keep_alive")==0 for x in self.server.payloads))
            with self.assertRaises(SystemExit):
                evaluate.main(["--models","missing:8b","--output",str(Path(temp)/"missing.json")])


if __name__ == "__main__":
    unittest.main()
