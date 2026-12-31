import unittest
import io
import json
from contextlib import redirect_stdout
from intent_quality import CASES, EXECUTION_CONTROLS, Sentinel, run

class IntentReplayTests(unittest.TestCase):
    def test_synthetic_intent_replay(self):
        # Simulate the legacy Windows console; the JSON report must remain lossless.
        with io.BytesIO() as raw:
            with io.TextIOWrapper(raw, encoding="cp1252", errors="strict") as console:
                with redirect_stdout(console):
                    rows=run(Sentinel(),["mock:8b"])
                console.flush()
                logged=[json.loads(line) for line in raw.getvalue().decode("cp1252").splitlines()]
        self.assertEqual([row["answer"] for row in logged], [row["answer"] for row in rows])
        self.assertEqual(len(rows),len(CASES))
        self.assertTrue(all(r["structural_pass"] for r in rows),rows)


    def test_execution_controls(self):
        rows=run(Sentinel(),["mock:8b"],cases=EXECUTION_CONTROLS)
        self.assertEqual(len(rows),3)
        self.assertTrue(all(r["structural_pass"] for r in rows),rows)
        self.assertTrue(all(r["execution_contract"].get("format_reinforced") for r in rows))
