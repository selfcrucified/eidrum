"""Smoke test for the deterministic replay benchmark; no Ollama required."""
import contextlib
import io
import unittest

from reasoning_replay import REPLAY_CASES, replay


class ReplayBenchmarkTests(unittest.TestCase):
    def test_all_targeted_cases_are_exact_and_cpu_only(self):
        with contextlib.redirect_stdout(io.StringIO()):
            rows=replay(["mock:8b"])
        self.assertEqual(len(rows),len(REPLAY_CASES))
        self.assertTrue(all(r["passed"] and r["inference_calls"]==0 for r in rows),rows)
