import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from eidrum.provider import ModelProvider
from eidrum.routing import choose_route
from eidrum.thinking import choose_thinking, thinking_stream, AUTO_BUDGET, MANUAL_BUDGET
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

    def test_auto_complex_and_manual_explicit_use_bounded_native_mode(self):
        p = NativeProvider()
        self.assertEqual(select(p, "Подумай тщательно над этим вариантом").budget, AUTO_BUDGET)
        self.assertEqual(select(p, "Исправь скрипт на Python").budget, AUTO_BUDGET)
        self.assertFalse(select(p, "Подумай тщательно", route_mode="manual").enabled)
        self.assertEqual(select(p, "Привет", mode="on", route_mode="manual").budget, MANUAL_BUDGET)
        self.assertEqual(p.capabilities, ["local:8b"]*3)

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
            self.assertNotIn("private", path.read_text())
            self.assertFalse(provider.live)
            payloads = [x for path,x in provider.calls if path == "/api/chat" and x["messages"]]
            self.assertEqual([x["think"] for x in payloads[:4]], [False,True,True,False])
            self.assertTrue(all(x["options"]["num_predict"] == AUTO_BUDGET for x in payloads))
    def test_busy_provider_not_unloaded(self):
        p = FakeOllama(busy=True)
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            calibration.run(p,"local:8b",Path(tmp)/"report.json")
        self.assertEqual(p.live,{"other:8b"})
        self.assertFalse(any(path=="/api/chat" for path,_ in p.calls))


if __name__ == "__main__":
    unittest.main()
