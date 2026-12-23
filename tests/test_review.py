import json
import sqlite3
import unittest

from eidrum.review import MAX_CONTEXT, MAX_DRAFT, migrate_review_schema, reviewed_stream, wants_review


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
