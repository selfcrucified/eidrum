import unittest
from dialogue_quality import CASES, MODES, messages_for, exact_pass, content_pass

class DialogueQualityTests(unittest.TestCase):
    def test_exact_scoring(self):
        self.assertTrue(exact_pass("Оттава.", ("оттава",), True, False))
        self.assertFalse(exact_pass("Оттава или Торонто", ("оттава",), True, False))
        self.assertFalse(exact_pass("Оттава", ("оттава",), True, True))

    def test_content_score_is_separate_and_conservative(self):
        case = CASES[0]
        self.assertTrue(content_pass(case,"Ответ: Оттава.",True,False))
        self.assertFalse(content_pass(case,"Оттава или Торонто",True,False))
        self.assertFalse(content_pass(case,"Ответ: Оттава.",True,True))

    def test_focused_history_shape_and_baseline(self):
        for case in CASES:
            clean, legacy, focused=[messages_for(case,m) for m in MODES]
            self.assertNotIn("[E1]",focused[0]["content"])
            self.assertEqual([x["role"] for x in focused],["system","user"])
            self.assertIn("[E1]",legacy[0]["content"])
            if case[0].startswith("correction_"):
                self.assertIn("Оспоренный ответ ИИ:",focused[0]["content"])
                self.assertEqual(clean[-2]["role"],"assistant")
            else:
                self.assertNotIn(case[-1],focused[0]["content"])
