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
        self.assertEqual(derive_contextual("замени 99 на 20",history).operation,"clarify")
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

    def test_explicit_ambiguity_labels_and_resolution(self):
        history=[("user","10% от 10?"),("assistant","999")]
        result=derive_contextual("замени 10 на 20",rows(history))
        self.assertEqual(result.operation,"clarify")
        self.assertEqual([o["parameter"] for o in result.options],["p","n"])
        self.assertIn("процент (10%)",result.solution.answer)
        self.assertIn("база расчёта (10)",result.solution.answer)
        history += [("user","замени 10 на 20"),("assistant","Процент?")]
        result=derive_contextual("процент",rows(history))
        self.assertEqual((result.operation,result.solution.answer),("resolve","2"))
        self.assertEqual(result.changes,({"parameter":"p","old":"10","new":"20"},))
        self.assertEqual(derive_contextual("базу",rows(history)).effective_prompt,"10% от 20?")
        self.assertEqual(derive_contextual("а если 20%?",rows(history)).effective_prompt,"20% от 10?")
        self.assertEqual(derive_contextual("не 10%, а 20%",rows(history)).effective_prompt,"20% от 10?")
        history += [("user","процент"),("assistant","-999"),("user","спасибо"),("assistant","не за что")]
        result=derive_contextual("а от 300?",rows(history))
        self.assertEqual(result.solution.answer,"60")
        self.assertEqual(result.source_ids,(1,3,5))
        self.assertEqual(derive_contextual("перепроверь ответ",rows(history)).solution.answer,"2")

    def test_pending_requires_clarification_until_explicitly_resolved(self):
        history=[("user","10% от 10?"),("assistant","1"),("user","замени 10 на 20"),("assistant","Число или процент?")]
        for prompt in ("перепроверь ответ","коэффициент","а от 300?"):
            self.assertEqual(derive_contextual(prompt,rows(history)).operation,"clarify")
        history += [("user","коэффициент"),("assistant","Готово.")]
        self.assertEqual(derive_contextual("база",rows(history)).effective_prompt,"10% от 20?")
        canceled=derive_contextual("отмени замену",rows(history))
        self.assertEqual((canceled.operation,canceled.solution.answer),("cancel","1"))
        history += [("user","отмени замену"),("assistant","99")]
        self.assertEqual(derive_contextual("а от 300?",rows(history)).solution.answer,"30")

    def test_no_resolution_without_real_pending_task(self):
        for history in ([("user","10% от 10?"),("assistant","Что менять, процент?")],
                        [("user","15% от 20?"),("assistant","1"),("user","замени 15 на 10"),("assistant","Процент?")],
                        [("user","10% от 10?"),("assistant","1"),("user","замени 10 на 20"),("assistant","Что?"),("user","Как дела?"),("assistant","Ок")]):
            self.assertIsNone(derive_contextual("процент",rows(history)))
        self.assertIsNone(derive_contextual("отмени замену",[]))

    def test_long_chain_ignores_ai_values_but_not_topic_boundary(self):
        history=[("user","15% от 240?"),("assistant","999999")]
        for n in range(300,1701,100):
            history += [("user",f"а от {n}?"),("assistant","999999")]
        self.assertEqual(derive_contextual("а если 20%?",rows(history)).solution.answer,"340")
        result=derive_contextual("перепроверь ответ",rows(history))
        self.assertEqual(result.solution.answer,"255")
        self.assertEqual(len(result.source_ids),16)
        self.assertIsNone(derive_contextual("а если 20%?",rows(history+[("user","Другой вопрос"),("assistant","ok")])))

    def test_ratio_format_is_preserved(self):
        history=rows([("user","Сколько процентов составляет 21 от 84?"),("assistant","100")])
        self.assertEqual(derive_contextual("а от 42?",history).solution.answer,"50%")
        self.assertEqual(derive_contextual("перепроверь ответ",history).solution.answer,"25%")

    def test_recheck_all_exact_solvers(self):
        for prompt,answer in (
            ("Все A являются B. Все B являются C. Следует ли, что все A являются C? Ответь ровно ДА или НЕТ.","ДА"),
            ("Если лампа включена, свет горит. Свет горит. Следует ли из этого обязательно, что лампа включена?","НЕТ"),
            ("Реши уравнение 4x + 5 = 21","4"),
        ):
            with self.subTest(prompt=prompt):
                result=derive_contextual("Перепроверь ответ",rows([("user",prompt),("assistant","НЕПРАВИЛЬНО")]))
                self.assertEqual(result.solution.answer,answer)

    def test_whole_logical_premise_replacement_and_recheck(self):
        root="Все A являются B. Все B являются C. Следует ли, что все A являются C? Ответь ровно ДА или НЕТ."
        history=[("user",root),("assistant","ДА")]
        edit="Замени условие «Все B являются C» на «Все C являются B»"
        result=derive_contextual(edit,rows(history))
        self.assertEqual(result.solution.answer,"НЕТ")
        self.assertEqual(result.changes[0]["parameter"],"premise")
        history += [("user",edit),("assistant","ДА")]
        self.assertEqual(derive_contextual("перепроверь ответ",rows(history)).solution.answer,"НЕТ")
        back='Замени условие "Все C являются B" на "Все B являются C"'
        self.assertEqual(derive_contextual(back,rows(history)).solution.answer,"ДА")
        existential=derive_contextual("Замени условие «Все C являются B» на «Некоторые C являются B»",rows(history))
        self.assertEqual((existential.operation,existential.solution.answer),("amend","НЕТ"))
        for bad in ("Замени условие «B» на «C»",
                    "Замени условие «Все C являются B» на «Большинство C являются B»",
                    "Замени условие «Следует ли, что все A являются C?» на «Все D являются E»"):
            result=derive_contextual(bad,rows(history))
            self.assertEqual(result.operation,"clarify")
            self.assertIn("Все C являются B",result.effective_prompt)

    def test_bad_numeric_replacement_does_not_change_premises(self):
        history=[("user","10% от 200?"),("assistant","20")]
        for bad in ("замени 999 на 1","замени 200 на -5"):
            result=derive_contextual(bad,rows(history))
            self.assertEqual(result.operation,"clarify")
            self.assertEqual(result.effective_prompt,"10% от 200?")
            self.assertEqual(result.changes,())
            extended=history+[("user",bad),("assistant","Произвёл замену.")]
            self.assertEqual(derive_contextual("а от 300?",rows(extended)).solution.answer,"30")

    def test_long_chain_boundary_asks_for_current_premises(self):
        history=[("user","15% от 240?"),("assistant","36")]
        for n in range(25):
            history += [("user",f"а от {300+n}?"),("assistant","wrong")]
        result=derive_contextual("а если 20%?",rows(history))
        self.assertEqual(result.operation,"clarify")
        self.assertIn("Повтори исходные условия",result.solution.answer)
        self.assertFalse(result.effective_prompt)

    def test_exact_task_lead_is_preserved(self):
        result=derive_contextual("а от 300?",rows([("user","Реши задачу: 10% от 200? Ответь только числом."),("assistant","999")]))
        self.assertEqual(result.solution.answer,"30")
        self.assertEqual(result.effective_prompt,"Реши задачу: 10% от 300? Ответь только числом.")
