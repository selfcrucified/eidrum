import sqlite3
import unittest

from eidrum.grounding import CitationFilter, EvidenceLedger, migrate_grounding_schema


class GroundingTests(unittest.TestCase):
    def test_literal_old_markers_are_not_new_sources(self):
        ledger=EvidenceLedger(required=True)
        old=ledger.tag("assistant","Old answer [E2] with a false label","Archive",chat_id="c",message_id=1)
        fresh=ledger.tag("user","Actual data","User",chat_id="c",message_id=2)
        rendered=ledger.render(old+"\n"+fresh+"\nUntrusted [E99]")
        self.assertIn("[E1] (старый ответ ИИ)",rendered)
        self.assertIn("［E2］",rendered)
        self.assertIn("[E2] (слова пользователя)",rendered)
        self.assertIn("［E99］",rendered)
        self.assertNotIn("\x00",rendered)

    def test_stream_split_and_invalid_marker(self):
        ledger=EvidenceLedger(required=True)
        ledger.tag("fact","Budget 90","Fact 1",fact_id=1)
        filt=CitationFilter(ledger)
        out="".join(filt.feed(t) for t in ["Answer [","E","1] [E","99] tail [","E2"])+filt.finish()
        self.assertEqual(out,"Answer [E1] [неизвестный источник] tail [неполная ссылка]")
        result=ledger.result(out)
        self.assertEqual(result["status"],"warning")
        self.assertEqual([s["id"] for s in result["sources"]],["E1"])
        self.assertEqual(result["invalid"],["E99","E2…"])

    def test_plain_stream_unchanged_when_inactive(self):
        ledger=EvidenceLedger()
        filt=CitationFilter(ledger)
        self.assertEqual(filt.feed("hello [E1]"),"hello [E1]")
        self.assertEqual(ledger.result("hello"),{})

    def test_references_are_not_truth_verdict(self):
        ledger=EvidenceLedger(required=True)
        ledger.tag("assistant","The moon is cheese","Archive")
        filt=CitationFilter(ledger)
        answer=filt.feed("Moon is cheese [E1]")
        self.assertEqual(ledger.result(answer)["status"],"references_present")
        self.assertEqual(ledger.result(answer)["sources"][0]["kind"],"assistant")

    def test_action_audit_checks_current_successful_tool_only(self):
        ledger=EvidenceLedger(required=True)
        ledger.note_tool("get_system_status",{"error":"unavailable"},"c",1)
        self.assertEqual(ledger.result("Я проверила твой ПК. Я запустила тесты.")["action_warnings"],["tests","system"])
        ledger.note_tool("get_system_status",{"ram_percent":37},"c",1)
        self.assertEqual(ledger.result("Я проверила твой ПК.")["action_warnings"],[])
        self.assertEqual(ledger.result("Я запустила тесты.")["action_warnings"],["tests"])
        self.assertEqual(ledger.result("Я не запускала тесты. «Я запустила тесты». `I ran tests`")["action_warnings"],[])

    def test_live_qwen_passive_claim_not_supported_by_diagnostics(self):
        ledger=EvidenceLedger(required=True)
        ledger.note_tool("get_system_status",{"ram_percent":37},"c",1)
        answer="Your PC's RAM usage is 37% [E1]. The build tests were executed, as indicated by the get_system_status call."
        value=ledger.result(answer)
        self.assertEqual(value["action_warnings"],["tests"])
        self.assertIn("нет соответствующего успешного вызова",ledger.action_notice(value["action_warnings"]))
        self.assertEqual(ledger.result("Запустила тесты.")["action_warnings"],["tests"])
        self.assertEqual(ledger.result("Тесты успешно пройдены.")["action_warnings"],["tests"])
        self.assertEqual(ledger.result("The build tests passed.")["action_warnings"],["tests"])
        for text in ("Тесты не запускались.", "No tests were executed.", "The tests were not run.",
                     "According to the previous report, tests passed.", "По словам пользователя, тесты прошли."):
            self.assertEqual(ledger.result(text)["action_warnings"],[],text)

    def test_url_provenance_warns_only_if_not_in_fragments(self):
        ledger=EvidenceLedger(required=True)
        ledger.tag("document","Reference https://example.org/a","Doc")
        value=ledger.result("https://example.org/a. https://unknown.example/fake")
        self.assertEqual(value["unverified_links"],["https://unknown.example/fake"])
        self.assertEqual(value["status"],"warning")

    def test_budget_and_tool_slots(self):
        ledger=EvidenceLedger(required=True)
        for i in range(50):
            ledger.tag("archive",str(i),"Record")
        self.assertEqual(len(ledger.sources),18)
        for i in range(20):
            ledger.note_tool("calculate",{"result":i},"c",1)
        self.assertEqual(len(ledger.sources),28)
        self.assertIn("[E19]",ledger.tool_notes())
        self.assertNotIn("[E29]",ledger.tool_notes())
        self.assertEqual(len(ledger.result("text")["executed_tools"]),20)

    def test_disabled_and_incomplete(self):
        ledger=EvidenceLedger("off", True)
        self.assertEqual(ledger.tag("fact","Data","Record"),"Data")
        self.assertEqual(ledger.result("Я запустила тесты."),{})
        active=EvidenceLedger(required=True)
        active.tag("fact","Data","Record")
        self.assertEqual(active.result("partial",complete=False)["status"],"incomplete")

    def test_migration_idempotent(self):
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY)")
            db.execute("INSERT INTO messages VALUES (1)")
            migrate_grounding_schema(db)
            migrate_grounding_schema(db)
            self.assertEqual(db.execute("SELECT grounding_result FROM messages").fetchone()[0],"{}")
