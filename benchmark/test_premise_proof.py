import unittest
from premise_proof import CASES,CONTROLS,run

class PremiseBenchmarkTests(unittest.TestCase):
    def test_exact_application_proofs_and_fallback(self):
        rows=run(["mock:8b"])
        proved=[r for r in rows if not r["control"]]
        self.assertEqual(len(proved),len(CASES))
        self.assertTrue(all(r["proved"] and r["proof_persisted"] and r["calls"]==0 for r in proved),proved)
        control=[r for r in rows if r["control"]]
        self.assertEqual(len(control),len(CONTROLS))
        self.assertTrue(all(r["fallback"] for r in control),control)
