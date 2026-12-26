import unittest
from intent_quality import CASES, Sentinel, run

class IntentReplayTests(unittest.TestCase):
    def test_synthetic_intent_replay(self):
        rows=run(Sentinel(),["mock:8b"])
        self.assertEqual(len(rows),len(CASES))
        self.assertTrue(all(r["structural_pass"] for r in rows),rows)
