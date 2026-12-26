import unittest
from eidrum.dialogue import DialogueIntent
from eidrum.execution import (ExecutionContract, explicit_format, execution_contract,
                              confirmation_prompt, formatted_stream)

def rows(task="Выведи обозначение. Ответь только кодом.",answer="Следующий этап — вывести код ZK-71."):
    return [{"id":2,"role":"assistant","content":answer},{"id":1,"role":"user","content":task}]

class ExecutionTests(unittest.TestCase):
    def contract(self,task="Выведи обозначение. Ответь только кодом.",answer="Следующий этап — вывести код ZK-71.",prompt="д",focus="ack"):
        recent=rows(task,answer)
        intent=DialogueIntent(focus,offer=answer if focus=="ack" else "")
        return execution_contract(intent,prompt,recent,recent)

    def test_terminal_format_preserves_full_original_sentence(self):
        for text,expected in [
                ("Длинное описание. Ответь на уточнение только кодом гарантии.","Ответь на уточнение только кодом гарантии."),
                ("Нужен ответ. Ответь только одним словом.","Ответь только одним словом."),
                ('Пример: «Ответь только кодом.»',""),
                ("> Ответь только кодом.",""),
                ("```\nОтветь только кодом.\n```",""),
                ("Ответь только кодом. Затем объясни его.",""),
                ("Return only the identifier.","Return only the identifier.")]:
            self.assertEqual(explicit_format(text),expected,text)

    def test_confirmation_expands_only_confirmed_offer(self):
        intent=DialogueIntent("ack",offer="Следующий этап — вывести код ZK-71.")
        self.assertIn(intent.offer,confirmation_prompt(intent,"д"))
        self.assertEqual(confirmation_prompt(DialogueIntent("followup"),"подробнее"),"подробнее")
        self.assertNotIn("исходном формате",confirmation_prompt(DialogueIntent("ack",offer="Хочешь, объясню расчёт?"),"да"))

    def test_literal_normalization_completeness_and_exact_case(self):
        c=self.contract()
        self.assertEqual(c.source_id,1)
        self.assertTrue(c.literal_offer)
        for text in ['Код гарантии: ZK-71','Код — ZK-71.','ZK-71.','print("ZK-71")','```python\nprint("ZK-71")\n```']:
            self.assertEqual(c.normalize(text),"ZK-71",text)
        for text in ["Вероятно, ZK-71.","ZK-71 или AB-72","Код: zk-71","Код: AB-72",
                     'print("ZK-71") # test','```python\nprint("ZK-71")','print("ZK-71")\n```',
                     "Код: ZK-71. Данные не подтверждены."]:
            self.assertEqual(c.normalize(text),text,text)

    def test_programming_request_disables_literal_cleanup(self):
        c=self.contract("Напиши Python-скрипт для вывода ZK-71. Ответь только кодом.")
        self.assertTrue(c.instruction)
        self.assertFalse(c.bounded)
        self.assertEqual(c.normalize('print("ZK-71")'),'print("ZK-71")')

    def test_multiple_or_absent_identifiers_disable_cleanup(self):
        for answer in ["Код: ZK-71 или AB-72.","Кода нет."]:
            self.assertFalse(self.contract(answer=answer).bounded)

    def test_user_change_and_offer_override_skip_prior_format(self):
        for prompt in ("подробнее","а почему?","а теперь с пояснениями"):
            self.assertFalse(self.contract(prompt=prompt,focus="followup").instruction)
        self.assertFalse(self.contract(answer="Хочешь, объясню расчёт?").instruction)
        self.assertFalse(self.contract(answer="Могу привести пример.").instruction)

    def test_followup_label_only_not_print_and_word(self):
        c=self.contract(task="Ответь на уточнение только кодом гарантии.",answer="Гарантию обозначает код QY-43.",prompt="а про гарантию?",focus="followup")
        self.assertEqual(c.normalize("Код гарантии: QY-43"),"QY-43")
        self.assertEqual(c.normalize('print("QY-43")'),'print("QY-43")')
        w=ExecutionContract(one_word=True)
        self.assertEqual(w.normalize("Красный."),"Красный")
        self.assertEqual(w.normalize("Не красный."),"Не красный.")

    def test_format_source_outside_selected_context_not_used(self):
        r=rows()
        self.assertFalse(execution_contract(DialogueIntent("followup"),"а что?",r,r[:1]).instruction)

    def test_format_stream_is_single_pass_and_bounded(self):
        c=self.contract();trace={}
        def sample(parts,reason="stop"):
            for part in parts[:-1]:
                yield {"message":{"content":part},"done":False}
            yield {"message":{"content":parts[-1]},"done":True,"done_reason":reason,"eval_count":9}
        got=list(formatted_stream(sample(["Код"," гарантии: ","ZK-71"]),c,trace))
        self.assertEqual(got[-1]["message"]["content"],"ZK-71")
        self.assertEqual(got[-1]["eval_count"],9)
        self.assertTrue(trace["output_format_normalized"])
        for parts,reason in [(["Код: ","ZK-71"],"length"), (["a"*201,"ZK-71"],"stop")]:
            trace={}
            got=list(formatted_stream(sample(parts,reason),c,trace))
            self.assertEqual("".join(x["message"]["content"] for x in got),"".join(parts))
            self.assertFalse(trace)

    def test_interrupted_stream_retains_partial_content(self):
        c=self.contract();trace={}
        def broken():
            yield {"message":{"content":"Код: ZK"},"done":False}
            raise RuntimeError("interrupted")
        stream=formatted_stream(broken(),c,trace)
        self.assertEqual(next(stream)["message"]["content"],"Код: ZK")
        with self.assertRaises(RuntimeError): next(stream)
        self.assertFalse(trace)
