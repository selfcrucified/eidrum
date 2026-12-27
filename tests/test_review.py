import json
import sqlite3
import unittest

from eidrum.review import CRITIQUE_SCHEMA, MAX_CONTEXT, MAX_DRAFT, migrate_review_schema, reviewed_stream, wants_review


class ScriptedProvider:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []
        self.closed = 0

    def stream(self, model, messages):
        self.calls.append((model, messages))
        try:
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            if isinstance(answer, list):
                yield from answer
            else:
                yield {"message": {"content": answer}, "done": False}
                yield {"message": {"content": ""}, "done": True, "eval_count": 1, "eval_duration": 10}
        finally:
            self.closed += 1


def verdict(value, *issues):
    return json.dumps({"verdict": value, "issues": list(issues)})


class ReviewTests(unittest.TestCase):
    def run_review(self, *answers, messages=None):
        provider = ScriptedProvider(*answers)
        result, stages = {}, []
        if messages is None:
            messages = [{"role": "system", "content": "Current value: 42"},
                        {"role": "user", "content": "What is the current value?"}]
        chunks = list(reviewed_stream(provider, "local:8b", messages, result, stages.append))
        text = "".join(c["message"].get("content", "") for c in chunks)
        self.assertEqual(len(provider.calls), provider.closed)
        self.assertTrue(chunks[-1]["done"])
        self.assertTrue(all(call[0] == "local:8b" for call in provider.calls))
        return text, result, stages, provider

    def test_explicit_and_auto_modes(self):
        self.assertTrue(wants_review("on", "Привет"))
        self.assertTrue(wants_review("auto", "Проверь свой ответ"))
        self.assertTrue(wants_review("auto", "Перепроверь расчёты"))
        self.assertFalse(wants_review("auto", "Проверь файл"))
        self.assertFalse(wants_review("auto", "Привет"))
        self.assertFalse(wants_review("off", "Проверь себя"))

    def test_pass_has_actual_context_no_tools(self):
        text, result, stages, p = self.run_review("42", verdict("pass"))
        self.assertEqual(text, "42")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(stages, ["draft", "review"])
        data = json.loads(p.calls[1][1][-1]["content"])
        self.assertEqual(data["transcript"][0]["content"], "Current value: 42")
        self.assertEqual(data["draft"], "42")

    def test_repair_only_after_recheck(self):
        text, result, stages, p = self.run_review("41", verdict("revise", "wrong value"), "42", verdict("pass"))
        self.assertEqual(text, "42")
        self.assertEqual(result, {"status": "revised", "reason": "", "passes": 4})
        self.assertEqual(stages, ["draft", "review", "repair", "recheck"])
        self.assertEqual(json.loads(p.calls[3][1][-1]["content"])["draft"], "42")

    def test_revision_does_not_pass(self):
        text, result, _, _ = self.run_review("41", verdict("revise", "wrong value"), "42", verdict("revise", "possible false positive"))
        self.assertEqual(text, "42")
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(result["passes"], 4)

    def test_uncertain_is_not_rewritten(self):
        text, result, _, _ = self.run_review("Maybe 42", verdict("uncertain", "missing evidence"))
        self.assertEqual(text, "Maybe 42")
        self.assertEqual(result["status"], "uncertain")

    def test_malformed_inconsistent_or_failed_critic(self):
        for invalid in ("not json", verdict("pass", "wrong"), verdict("revise"), RuntimeError("offline"),
                        verdict("uncertain", "x" * 351), json.dumps({"verdict": [], "issues": []})):
            with self.subTest(invalid=invalid):
                text, result, stages, _ = self.run_review("42", invalid)
                self.assertEqual(text, "42")
                self.assertEqual(result["status"], "failed")
                self.assertEqual(stages, ["draft", "review"])

    def test_repair_failure_preserves_draft_with_warning(self):
        text, result, _, _ = self.run_review("41", verdict("revise", "wrong value"), RuntimeError("offline"))
        self.assertEqual(text, "41")
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(result["passes"], 3)

    def test_failed_second_review_warns(self):
        text, result, _, _ = self.run_review("41", verdict("revise", "wrong value"), "42", "invalid")
        self.assertEqual(text, "42")
        self.assertEqual(result["status"], "uncertain")

    def test_oversized_or_image_context_skips(self):
        for message in ({"role": "user", "content": "x"*MAX_CONTEXT+"!"},
                        {"role": "user", "content": "image", "images": ["data"]}):
            text, result, stages, _ = self.run_review("42", messages=[message])
            self.assertEqual(text, "42")
            self.assertEqual(result["status"], "skipped")
            self.assertEqual(stages, [])

    def test_oversized_answer_keeps_every_chunk(self):
        text, result, stages, _ = self.run_review([
            {"message": {"content": "x"*MAX_DRAFT}, "done": False},
            {"message": {"content": "!"}, "done": False},
            {"message": {"content": "tail"}, "done": True},
        ])
        self.assertEqual(text, "x"*MAX_DRAFT+"!tail")
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(stages, ["draft"])

    def test_incomplete_draft_never_passes(self):
        text, result, _, _ = self.run_review([
            {"message": {"content": "partial"}, "done": True, "done_reason": "length"}
        ])
        self.assertEqual(text, "partial")
        self.assertEqual(result["status"], "uncertain")

    def test_legacy_migration(self):
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY)")
            db.execute("INSERT INTO messages VALUES (1)")
            migrate_review_schema(db)
            migrate_review_schema(db)
            self.assertEqual(db.execute("SELECT review_result FROM messages").fetchone()[0], "{}")

    def test_structured_critic_only_and_recheck(self):
        class StructuredProvider(ScriptedProvider):
            schemas = []
            def stream_structured(self, model, messages, schema):
                self.schemas.append(schema)
                return self.stream(model,messages)
        provider=StructuredProvider("41",verdict("revise","wrong"),"42",verdict("pass"))
        result={}
        messages=[{"role":"user","content":"What is 6 times 7?"}]
        chunks=list(reviewed_stream(provider,"local:8b",messages,result,lambda _:None))
        self.assertEqual(chunks[-1]["message"]["content"],"42")
        self.assertEqual(result["status"],"revised")
        self.assertEqual(provider.schemas,[CRITIQUE_SCHEMA,CRITIQUE_SCHEMA])
        self.assertEqual(len(provider.calls),4)

    def test_duplicate_fields_cannot_pass_review(self):
        for raw in ('{"verdict":"revise","verdict":"pass","issues":[]}',
                    '{"verdict":"pass","issues":["wrong"],"issues":[]}'):
            text,result,_,p=self.run_review("42",raw)
            self.assertEqual(text,"42")
            self.assertEqual(result["status"],"failed")
            self.assertEqual(len(p.calls),2)


    def test_exact_review_repairs_wrong_draft_without_auditor_or_second_model_pass(self):
        for prompt,draft,expected in (
            ("Сколько составляет 15% от 240? Ответь только числом.","48","36"),
            ("Все A являются B. Все B являются C. Следует ли, что все A являются C? Ответь ровно ДА или НЕТ.","НЕТ","ДА"),
            ("Сколько процентов составляет 21 от 84? Ответь только числом.","25%","25"),
            ("Если A, B. Не B. Следует ли из этого обязательно, что не A? Ответь ровно ДА или НЕТ.","НЕТ","ДА"),
            ("Если A, B. A. Не B. Следует ли из этого обязательно, что C? Ответь ровно ДА или НЕТ.","ДА","Условия противоречат друг другу."),
        ):
            with self.subTest(prompt=prompt):
                text,result,stages,p=self.run_review(draft,messages=[{"role":"user","content":prompt}])
                self.assertEqual(text,expected)
                self.assertEqual(result["status"],"revised")
                self.assertEqual(result["method"],"symbolic")
                self.assertEqual(result["passes"],1)
                self.assertEqual(stages,["draft","review"])
                self.assertEqual(len(p.calls),1)

    def test_exact_review_correct_and_incomplete_draft(self):
        messages=[{"role":"user","content":"15% от 240? Ответь только числом."}]
        text,result,_,p=self.run_review("36",messages=messages)
        self.assertEqual((text,result["status"],result["method"],len(p.calls)),("36","passed","symbolic",1))
        text,result,_,p=self.run_review([{"message":{"content":"4"},"done":True,"done_reason":"length"}],messages=messages)
        self.assertEqual((text,result["status"],result["method"],len(p.calls)),("36","revised","symbolic",1))

    def test_exact_review_does_not_replace_freeform_or_quoted_task(self):
        for prompt in ("15% от 240? Объясни как.","Цитата: «15% от 240? Ответь только числом.»",
                       "15% от 240?","Как вычислить 15% от 240? Ответь только числом."):
            text,result,_,p=self.run_review("Объяснение",verdict("pass"),messages=[{"role":"user","content":prompt}])
            self.assertEqual(text,"Объяснение")
            self.assertEqual(result["status"],"passed")
            self.assertNotIn("method",result)
            self.assertEqual(len(p.calls),2)
