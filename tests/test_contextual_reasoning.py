import unittest
from eidrum.contextual_reasoning import derive_contextual
from eidrum.dialogue import disputed_context
from benchmark.contextual_quality import CASES, score

def rows(history):
    return [dict(id=i, role=role, content=text) for i,(role,text) in reversed(list(enumerate(history,1)))]

class ContextualTests(unittest.TestCase):
    def test_exact_cases(self):
        for case,history,prompt,expected in CASES[:-1]:
            with self.subTest(case=case):
                result=derive_contextual(prompt,rows(history))
                self.assertIsNotNone(result)
                self.assertTrue(score(expected,result.solution.answer))
                self.assertEqual(result.source_ids,tuple(i for i,(r,_) in enumerate(history,1) if r=="user"))

    def test_scope_and_ambiguity(self):
        history=rows([("user","10% от 10?"),("assistant","99")])
        self.assertEqual(derive_contextual("не 10%, а 20%",history).solution.answer,"2")
        self.assertEqual(derive_contextual("замени 10 на 20",history).operation,"clarify")
        self.assertIsNone(derive_contextual("замени 99 на 20",history))
        self.assertIsNone(derive_contextual("а от 300?",[dict(role="user",content="расскажи анекдот")]+history))
        self.assertIsNone(derive_contextual("а от 300?",[dict(history[0],attachments=[1]),history[1]]))
        self.assertIsNone(derive_contextual("а от 300?",[]))
        self.assertIsNone(derive_contextual("а от 300? и расскажи анекдот",history))

    def test_invalid_batch(self):
        history=rows([("user","Из партии в 200 деталей 10% отбраковали. Сколько годных?")])
        self.assertEqual(derive_contextual("а если вернули 30 из отбракованных?",history).solution.status,"inconsistent")
        self.assertEqual(derive_contextual("а если партия 201 деталей?",history).solution.status,"underdetermined")

    def test_correction_anchor(self):
        _,history,_,_=CASES[-1]
        context=disputed_context(rows(history))
        self.assertIn("Какая столица Австралии?",context)
        self.assertIn("Не знаю.",context)
        for error in ("Сидней.","Мельбурн.","Брисбен.","Это про кино."):
            self.assertNotIn(error,context)
