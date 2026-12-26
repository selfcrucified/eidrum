import unittest
from source_quality import CASES,Sentinel,run
class SourceQualityTests(unittest.TestCase):
    def test_synthetic_source_contract(self):
        rows=run(Sentinel(),["mock:8b"])
        self.assertEqual(len(rows),len(CASES))
        self.assertTrue(all(r["structural"] for r in rows),rows)
        self.assertTrue(all(r["exact"] for r in rows if r["calls"]==0),rows)
