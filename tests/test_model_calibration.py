import copy
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eidrum import model_calibration as c

TAGS = {"mock:8b": "a"*64, "coder:7b": "b"*64}

def fixture():
    return {"version": c.VERSION, "fingerprint": c.FINGERPRINT, "complete": True,
            "system": c.SYSTEM, "options": dict(c.OPTIONS), "host_key": c.host_key(),
            "models": {tag: {"digest": digest} for tag, digest in TAGS.items()},
            "results": [
                {"model": tag, "case": case, "answer": expected, "finished": True,
                 "truncated": False, "error": None, "wall_s": 1.0, "first_s": .1,
                 "load_ns": 10, "vram_mib": 4000, "pass": True}
                for tag in TAGS for case, _, _, expected in c.CASES
            ]}

class CalibrationTests(unittest.TestCase):
    def test_quality_gate_and_recomputed_answers(self):
        report = fixture()
        for row in report["results"]:
            if row["case"] not in {case[0] for case in c.ROLE_CASES["fast"]} or (
                    row["model"] == "coder:7b" and row["case"] == "greeting"):
                row["answer"] = "wrong"  # forged pass flag is ignored
        out = c.recommend(report, TAGS)
        self.assertEqual(out["suggestions"]["fast"], {"model": "mock:8b", "reason": "quality_lead"})
        for role in ("code", "deep"):
            self.assertEqual(out["suggestions"][role], {"model": None, "reason": "quality_below_threshold"})

    def test_tied_quality_requires_comparable_speed(self):
        report = fixture()
        self.assertEqual(c.recommend(report, TAGS)["suggestions"]["fast"]["reason"], "near_tie")
        for row in report["results"]:
            if row["model"] == "mock:8b":
                row["wall_s"] = .5
        out = c.recommend(report, TAGS)
        self.assertEqual(out["suggestions"]["deep"]["model"], "mock:8b")
        self.assertEqual(out["suggestions"]["deep"]["reason"], "warm_latency_lead")
        self.assertIsNone(c.recommend(report, TAGS, local_host="f"*64)["suggestions"]["deep"]["model"])
        for row in report["results"]:
            if row["model"] == "mock:8b" and row["case"] != "greeting":
                row["load_ns"] = 2_000_000_000
        self.assertEqual(c.recommend(report, TAGS)["suggestions"]["fast"]["reason"], "latency_not_comparable")

    def test_stale_digest_and_missing_model_excluded(self):
        report = fixture()
        for installed in ({"mock:8b": "c"*64, "coder:7b": TAGS["coder:7b"]},
                          {"coder:7b": TAGS["coder:7b"]}):
            out = c.recommend(report, installed)
            self.assertEqual(out["excluded"], ["mock:8b"])
            self.assertEqual(out["suggestions"]["fast"]["reason"], "insufficient_comparison")

    def test_incomplete_duplicate_tampered_and_invalid_metrics(self):
        edits = [lambda r: r.update(complete=False), lambda r: r["results"].pop(),
                 lambda r: r["results"].__setitem__(1, copy.copy(r["results"][0])),
                 lambda r: r.update(fingerprint="wrong"),
                 lambda r: r["results"][0].update(wall_s=10**1000),
                 lambda r: r["results"][0].update(first_s=2),
                 lambda r: r["results"][0].update(wall_s=float("nan"))]
        for edit in edits:
            report = fixture()
            edit(report)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                c.recommend(report, TAGS)

    def test_partial_or_truncated_answers_never_pass(self):
        row = fixture()["results"][0]
        self.assertTrue(c.passed(row, c.CASES[0][3]))
        for changes in ({"finished":False}, {"error":"bad"}, {"truncated": True}):
            self.assertFalse(c.passed(dict(row, **changes), c.CASES[0][3]))


class FakeOllama:
    def __init__(self):
        self.live = set()
        self.calls = []
    def model_digests(self):
        return TAGS
    def _open(self, path, payload, timeout):
        self.calls.append((path, payload))
        if path == "/api/ps":
            data = {"models":[{"name":tag, "size_vram":4000*1024**2} for tag in self.live]}
        elif path == "/api/version":
            data = {"version":"mock"}
        elif path == "/api/chat":
            tag = payload["model"]
            if not payload["messages"]:
                self.live.discard(tag)
                data = {"done":True}
            else:
                self.live.add(tag)
                assert payload["think"] is False
                expected = next(case[3] for case in c.CASES if case[2] == payload["messages"][1]["content"])
                events = [{"message":{"content":expected}},
                          {"done":True,"done_reason":"stop","load_duration":10}]
                return io.BytesIO("\n".join(json.dumps(event) for event in events).encode())
        else:
            raise AssertionError(path)
        return io.BytesIO(json.dumps(data).encode())


class RunnerTests(unittest.TestCase):
    def test_successful_runner_preserves_idle_and_reports_every_case(self):
        provider = FakeOllama()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            path = Path(tmp)/"report.json"
            result = c.run(provider, list(TAGS), path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), result)
            self.assertEqual(len(result["results"]), 32)
            c.validate_report(result)
            self.assertFalse(provider.live)
            self.assertTrue(all(row["vram_mib"] == 4000 for row in result["results"]))
            with self.assertRaises(ValueError):
                c.run(provider, list(TAGS), path)

    def test_busy_provider_not_unloaded(self):
        provider = FakeOllama()
        provider.live.add("other")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                c.run(provider, list(TAGS), Path(tmp)/"report.json")
        self.assertEqual(provider.live, {"other"})
        self.assertFalse(any(path == "/api/chat" for path, _ in provider.calls))


if __name__ == "__main__":
    unittest.main()
