import unittest
from intent_quality import CASES, EXECUTION_CONTROLS, Sentinel, run

class IntentReplayTests(unittest.TestCase):
    def test_synthetic_intent_replay(self):
        rows=run(Sentinel(),["mock:8b"])
        self.assertEqual(len(rows),len(CASES))
        self.assertTrue(all(r["structural_pass"] for r in rows),rows)


    def test_execution_controls(self):
        rows=run(Sentinel(),["mock:8b"],cases=EXECUTION_CONTROLS)
        self.assertEqual(len(rows),3)
        self.assertTrue(all(r["structural_pass"] for r in rows),rows)
        self.assertTrue(all(r["execution_contract"].get("format_reinforced") for r in rows))
