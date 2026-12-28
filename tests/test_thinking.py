import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from eidrum.provider import ModelProvider
from eidrum.routing import choose_route, Route
from eidrum.thinking import choose_thinking, thinking_stream, AUTO_BUDGET, MANUAL_BUDGET, select_depth
from eidrum import thinking_calibration as calibration


class NativeProvider(ModelProvider):
    def __init__(self, chunks=(), support=True):
        self.chunks = chunks
        self.support = support
        self.capabilities = []
        self.native = []
        self.normal = 0
        self.closed = 0

    def supports_thinking(self, model):
        self.capabilities.append(model)
        return self.support

    def stream_thinking(self, model, messages, budget):
        self.native.append((model, budget))
        try:
            for chunk in self.chunks:
                if isinstance(chunk, Exception):
                    raise chunk
                yield chunk
        finally:
            self.closed += 1

    def stream(self, model, messages):
        self.normal += 1
        yield {"done": True, "message": {"content": "fallback"}}


def select(provider, prompt, mode="auto", route_mode="auto", review_mode="auto", **kw):
    route = choose_route(prompt, route_mode, review_mode, attachments=kw.get("attachments", False),
                         agent=kw.pop("agent", False))
    return choose_thinking(mode, route, prompt, kw.pop("model", "local:8b"), provider,
                           route_mode=route_mode, review_mode=review_mode, **kw)


class ThinkingPolicyTests(unittest.TestCase):
    def test_auto_skips_ordinary_fast_simple_code_without_capability_lookup(self):
        p = NativeProvider()
        for prompt in ("Привет", "Расскажи о Linux", "Напиши скрипт на Python", "Вспомни наш разговор"):
            self.assertFalse(select(p, prompt).enabled)
        self.assertEqual(p.capabilities, [])

    def test_factual_and_correction_focus_use_bounded_auto_thinking(self):
        for reason in ("standalone_fact", "correction_request"):
            route = Route("chat", reason, False, "local")
            p = NativeProvider()
            choice = choose_thinking("auto", route, "Вопрос", "local:8b", p)
            self.assertEqual(choice.budget, 1024)
            self.assertTrue(choice.enabled)
            self.assertFalse(choose_thinking("off", route, "Вопрос", "local:8b", p).enabled)
            self.assertFalse(choose_thinking("auto", route, "Вопрос", "local:8b", NativeProvider(support=False)).enabled)

    def test_auto_complex_and_manual_explicit_use_bounded_native_mode(self):
        p = NativeProvider()
        self.assertEqual(select(p, "Подумай тщательно над этим вариантом").budget, AUTO_BUDGET)
        self.assertEqual(select(p, "Исправь скрипт на Python").budget, AUTO_BUDGET)
        self.assertFalse(select(p, "Подумай тщательно", route_mode="manual").enabled)
        self.assertEqual(select(p, "Привет", mode="on", route_mode="manual").budget, MANUAL_BUDGET)
        self.assertEqual(p.capabilities, ["local:8b"]*3)

    def test_adaptive_depth_and_explicit_override(self):
        p = NativeProvider()
        self.assertEqual(select(p, "Подумай быстро над решением").budget, 512)
        self.assertEqual(select(p, "Подумай глубже, только число").budget, 2048)
        self.assertEqual(select(p, "Проверь все варианты").depth, "deep")
        self.assertEqual(select(p, "Подумай тщательно, ответь одним словом").budget, 1024)
        self.assertEqual(select(p, "Исправь скрипт на Python: "+ "x"*1700).budget, 2048)
        self.assertEqual(select(p, "Подумай быстро, проанализируй пошагово").budget, 2048)
        forced=select(p,"Подумай глубже",depth="quick")
        self.assertEqual((forced.budget,forced.depth_reason),(512,"explicit_depth"))
        self.assertEqual(select(p,"Вопрос",mode="on",depth="standard").budget,1024)
        self.assertFalse(select(p,"Привет",depth="deep").enabled)
        self.assertFalse(select(p,"Подумай глубже",mode="off",depth="deep").enabled)
        self.assertFalse(select(p,"Посчитай 12*8",mode="on",depth="deep").enabled)
        self.assertFalse(select(p,"Обычный текст "+ "x"*2000).enabled)
        self.assertEqual(select_depth("auto","Исправь скрипт на Python ```text\n подумай глубже ```")[0],"standard")

    def test_explicit_self_review_special_routes_attachments_and_vision_win(self):
        p = NativeProvider()
        for prompt, kw in (("Проверь свой ответ", {}), ("Сложный вопрос", {"review_mode":"on"}),
                           ("Посчитай 2+3", {}), ("Вопрос", {"agent":True}), ("Вопрос", {"attachments":True}),
                           ("Вопрос", {"images":True}), ("Вопрос", {"model":"mock-vl:8b"})):
            with self.subTest(prompt=prompt, kw=kw):
                self.assertFalse(select(p, prompt, mode="on", **kw).enabled)
        self.assertEqual(p.capabilities, [])

    def test_fail_closed_missing_capability(self):
        for support, reason in ((False, "unsupported"), (None, "capability_unknown"), ("thinking", "capability_unknown")):
            p = NativeProvider(support=support)
            result = select(p, "Подумай тщательно")
            self.assertFalse(result.enabled)
            self.assertEqual(result.reason, reason)


class ThinkingStreamTests(unittest.TestCase):
    def stream(self, chunks):
        provider = NativeProvider(chunks)
        choice = select(provider, "Подумай тщательно")
        meta, phases = choice.metadata(), []
        stream = thinking_stream(provider, "local:8b", [], choice, meta, phases.append)
        return provider, stream, meta, phases

    def test_reasoning_never_emitted_and_observation_recorded(self):
        p, stream, meta, phases = self.stream([
            {"message":{"thinking":"private thought"}},
            {"message":{"content":"final "}},
            {"message":{"content":"answer"}, "done":True, "done_reason":"stop"}])
        chunks = list(stream)
        self.assertEqual("".join(c["message"]["content"] for c in chunks), "final answer")
        self.assertNotIn("private thought", json.dumps(chunks))
        self.assertEqual(meta["status"], "completed")
        self.assertTrue(meta["observed"])
        self.assertEqual(phases, ["starting", "thinking", "answer"])
        self.assertEqual(p.normal, 0)
        self.assertEqual(p.closed, 1)

    def test_empty_truncated_or_errored_native_response_falls_back_once(self):
        for chunks in (
            [{"message":{"thinking":"hidden"},"done":True,"done_reason":"length"}],
            [{"message":{"thinking":"hidden"}}, RuntimeError("fail")],
            [{"message":{"content":"   "},"done":True}],
            [{"message":{"tool_calls":[{"function":{"name":"bad"}}]}}],
            [],
        ):
            with self.subTest(chunks=chunks):
                p, stream, meta, phases = self.stream(chunks)
                self.assertEqual(list(stream)[-1]["message"]["content"], "fallback")
                self.assertEqual(meta["status"], "fallback")
                self.assertEqual(p.normal, 1)
                self.assertEqual(p.closed, 1)
                self.assertEqual(phases[-1], "fallback")

    def test_consumer_closes_on_final_fallback_frame_without_false_interruption(self):
        p, stream, meta, _ = self.stream([{"message":{"thinking":"hidden"},"done":True,"done_reason":"length"}])
        final = next(stream)
        self.assertTrue(final["done"])
        stream.close()
        self.assertEqual(meta["status"],"fallback")
        self.assertEqual(meta["attempts"],2)

    def test_after_visible_text_no_duplicate_or_unbounded_retry(self):
        p, stream, meta, _ = self.stream([{"message":{"content":"partial"},"done":True,"done_reason":"length"}])
        self.assertEqual(list(stream)[0]["message"]["content"], "partial")
        self.assertEqual(meta["status"], "truncated")
        self.assertEqual(p.normal, 0)
        p, stream, meta, _ = self.stream([{"message":{"content":"partial"}}, RuntimeError("break")])
        self.assertEqual(next(stream)["message"]["content"], "partial")
        with self.assertRaises(RuntimeError):
            next(stream)
        self.assertEqual(meta["status"], "interrupted")
        self.assertEqual(p.normal, 0)
        self.assertEqual(p.closed, 1)

    def test_cancellation_closes_native_without_retry(self):
        p, stream, meta, _ = self.stream([{"message":{"content":"partial"}}, {"message":{"content":"not sent"},"done":True}])
        next(stream)
        stream.close()
        self.assertEqual(p.closed, 1)
        self.assertEqual(p.normal, 0)


class FakeOllama:
    def __init__(self, busy=False):
        self.live = {"other:8b"} if busy else set()
        self.calls = []
    def supports_thinking(self, model):
        return True
    def model_digests(self):
        return {"local:8b":"a"*64}
    def _open(self, path, payload, timeout):
        self.calls.append((path,payload))
        if path == "/api/ps":
            data = {"models":[{"name":tag} for tag in self.live]}
        elif path == "/api/version":
            data = {"version":"mock"}
        elif path == "/api/chat":
            if not payload["messages"]:
                self.live.discard(payload["model"])
                data = {"done":True}
            else:
                self.live.add(payload["model"])
                expected=next(c[3] for c in calibration.TEST_CASES if c[2]==payload["messages"][1]["content"])
                chunks = ([{"message":{"thinking":"private"}}] if payload["think"] else []) + [
                    {"message":{"content":expected},"done":True,"done_reason":"stop","load_duration":0,"eval_count":2}]
                return io.BytesIO("\n".join(json.dumps(c) for c in chunks).encode())
        else:
            raise AssertionError(path)
        return io.BytesIO(json.dumps(data).encode())


def sweep_fixture(model="local:8b", digest="a"*64):
    rows = []
    for case in calibration.TEST_CASES:
        case_id, role, _, expected = case
        rank = [c[0] for c in calibration.TEST_CASES if c[1] == role].index(case_id)
        for depth, enabled, budget in calibration.SWEEP_CONFIGS:
            limit = {"off":4,"quick":5,"standard":6,"deep":6}[depth]
            rows.append({"model":model,"case":case_id,"role":role,"depth":depth,
                         "think":enabled,"budget":budget,"answer":expected if rank<limit else "wrong",
                         "thinking_chars":100 if enabled else 0,"wall_s":1.0,"first_s":.5,"load_ns":0,
                         "eval_count":2,"finished":True,"truncated":False,"error":None,"passed":False})
    return {"version":calibration.SWEEP_VERSION,"fixture_fingerprint":calibration.FINGERPRINT,
            "complete":True,"model":model,"digest":digest,"host_key":"b"*64,
            "options":dict(calibration.SWEEP_OPTIONS),"results":rows,"summary":{"fake":"ignored"}}


class DepthRecommendationTests(unittest.TestCase):
    def test_accuracy_first_then_smallest_ceiling_and_ignore_forged_scores(self):
        r=sweep_fixture()
        out=calibration.recommend_depth(r,{"local:8b":"a"*64})
        self.assertEqual(out["suggestions"]["code"]["depth"],"standard")
        self.assertEqual(out["suggestions"]["deep"]["depth"],"standard")
        self.assertEqual(out["evidence"]["code"]["off"]["passed"],4)
        self.assertEqual(out["evidence"]["code"]["standard"]["passed"],6)
        self.assertEqual(calibration.recommend_depth(r,{"local:8b":"c"*64})["suggestions"]["code"]["reason"],"model_identity_changed")

    def test_no_gain_regression_errors_truncation_or_unobserved_thinking(self):
        r=sweep_fixture()
        for row in r["results"]:
            if row["role"]!="code":continue
            if row["depth"]=="quick" and row["case"]=="alias":
                row["answer"]="wrong" # loses a baseline-correct case
            if row["depth"]=="quick" and row["case"]=="bug_fix":
                row["answer"]="B" # retains five correct, still regression
            if row["depth"]=="standard" and row["case"]=="bug_fix":
                row["truncated"]=True
            if row["depth"]=="deep" and row["case"]=="bug_fix":
                row["thinking_chars"]=0
        out=calibration.recommend_depth(r)
        self.assertIsNone(out["suggestions"]["code"]["depth"])
        self.assertEqual(out["suggestions"]["deep"]["depth"],"standard")
        r["results"][0]["error"]="error"
        self.assertEqual(calibration.recommend_depth(r)["suggestions"]["code"]["reason"],"baseline_invalid")

    def test_incomplete_duplicate_and_forged_configuration_rejected(self):
        original=sweep_fixture()
        for mutator in (lambda r:r.update(complete=False),lambda r:r["results"].pop(),
                        lambda r:r["results"].__setitem__(1,r["results"][0]),
                        lambda r:r["results"][0].update(budget=512),
                        lambda r:r["results"][0].update(wall_s=float("nan")),
                        lambda r:r["results"][0].update(thinking_chars=True)):
            r=copy.deepcopy(original);mutator(r)
            with self.assertRaises(ValueError):
                calibration.recommend_depth(r)


class ThinkingCalibrationTests(unittest.TestCase):
    def test_paired_comparison_equal_budget_no_thoughts_saved(self):
        provider = FakeOllama()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            path = Path(tmp)/"report.json"
            result = calibration.run(provider, "local:8b", path)
            self.assertTrue(result["complete"])
            self.assertEqual(len(result["results"]),24)
            self.assertEqual(result["summary"]["on"]["passed"],12)
            self.assertEqual(result["summary"]["off"]["passed"],12)
            self.assertEqual(result["summary"]["on"]["observed_thinking"],12)
            self.assertNotIn("private", path.read_text(encoding="utf-8"))
            self.assertFalse(provider.live)
            payloads = [x for path,x in provider.calls if path == "/api/chat" and x["messages"]]
            self.assertEqual([x["think"] for x in payloads[:4]], [False,True,True,False])
            self.assertTrue(all(x["options"]["num_predict"] == AUTO_BUDGET for x in payloads))
    def test_sweep_rotates_exact_budgets_and_never_recommends_without_gain(self):
        p=FakeOllama()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            path=Path(tmp)/"sweep.json"
            r=calibration.run_sweep(p,"local:8b",path)
            self.assertEqual(len(r["results"]),48)
            self.assertTrue(r["complete"])
            self.assertEqual(r["summary"]["suggestions"]["code"]["reason"],"no_quality_gain")
            self.assertIsNone(r["summary"]["suggestions"]["deep"]["depth"])
            self.assertFalse(p.live)
            self.assertNotIn("private",path.read_text(encoding="utf-8"))
            self.assertEqual([x["depth"] for x in r["results"][:8]],["off","quick","standard","deep","quick","standard","deep","off"])
            self.assertEqual([x["budget"] for x in r["results"][:4]],[2048,512,1024,2048])

    def test_busy_provider_not_unloaded(self):
        p = FakeOllama(busy=True)
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            calibration.run(p,"local:8b",Path(tmp)/"report.json")
        self.assertEqual(p.live,{"other:8b"})
        self.assertFalse(any(path=="/api/chat" for path,_ in p.calls))


if __name__ == "__main__":
    unittest.main()
