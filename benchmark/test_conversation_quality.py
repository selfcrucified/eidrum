import unittest
from conversation_quality import CASES, score

class ConversationQualityTests(unittest.TestCase):
    def test_scoring_covers_each_synthetic_case(self):
        positive={"ack":"Красный.", "choice":"Какой вариант: красный или синий?",
                  "followup":"Гром.", "refine":"Возьми ключи, зонт и паспорт.",
                  "reaction":"Неудачно ответила. Давай исправлю.",
                  "repeat":"Другая короткая шутка с новой развязкой.",
                  "orphan":"Что именно продолжить?", "critique":"Ладно, не зашло."}
        self.assertEqual(set(positive),{case[0] for case in CASES})
        for case,text in positive.items():
            self.assertTrue(score(case,text),case)
            self.assertFalse(score(case,"[E1] "+text),case)
    def test_failures_that_motivated_change(self):
        self.assertFalse(score("choice","Я выбираю красный."))
        self.assertFalse(score("reaction","Еблан, ты сам-то в порядке?"))
        self.assertFalse(score("refine","Возьми ключи и зонт."))
        self.assertFalse(score("repeat","Колобок повесился. Конец истории."))
        self.assertFalse(score("orphan","Уже сделала."))
