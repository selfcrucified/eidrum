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
        ledger.render(ledger.tag("fact","Budget 90","Fact 1",fact_id=1))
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
        ledger.render(ledger.tag("assistant","The moon is cheese","Archive"))
        filt=CitationFilter(ledger)
        answer=filt.feed("Moon is cheese [E1]")
        self.assertEqual(ledger.result(answer)["status"],"weak_sources")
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
        ledger.render(ledger.tag("document","Reference https://example.org/a","Doc"))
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


class ClaimAuditTests(unittest.TestCase):
    def ledger(self, *sources):
        ledger = EvidenceLedger(required=True)
        for kind, content in sources:
            ledger.render(ledger.tag(kind, content, "Source"))
        return ledger

    def audit(self, ledger, answer):
        f = CitationFilter(ledger)
        return ledger.result(f.feed(answer)+f.finish())

    def test_exact_literals_and_long_fragment_not_just_preview(self):
        ledger = self.ledger(("document", "x "*300+"Version v1.2.3. Дата 2026-12-24. Полная исходная цитата."))
        out = self.audit(ledger, 'Версия 1.2.3 [E1]. Дата 24.12.2026 [E1]. Цитата: «Полная исходная цитата» [E1].')
        self.assertEqual(out["status"], "references_present")
        self.assertEqual(out["claim_audit"]["checked"], 3)
        self.assertEqual(out["claim_audit"]["matched"], 3)
        self.assertNotIn("Полная исходная", out["sources"][0]["preview"])

    def test_citation_locality_and_precise_mismatches(self):
        ledger = self.ledger(("document", "v1.2.30; 2026-12-23; Старое описание."),
                             ("document", "v1.2.3; 2026-12-24; Новое описание."))
        out = self.audit(ledger, "Version v1.2.3 [E1]. Дата 24.12.2026. [E1] Цитата: «Новое описание» [E1].")
        self.assertEqual(out["status"], "warning")
        self.assertEqual([x["kind"] for x in out["claim_audit"]["issues"]], ["version", "date", "quote"])
        self.assertTrue(all(x["sources"] == ["E1"] for x in out["claim_audit"]["issues"]))
        self.assertIn("не доказательство ошибки", ledger.claim_notice(out["claim_audit"]))

    def test_structured_metric_uses_correct_field_and_rounding(self):
        ledger = EvidenceLedger(required=True)
        ledger.note_tool("get_system_status", {"ram_percent": 37.2, "cpu_percent": 99.0}, "c", 1)
        ledger.tool_notes()
        out = self.audit(ledger, "RAM 99% [E1]. CPU usage is 99% [E1]. ОЗУ: 37% [E1].")
        self.assertEqual(out["claim_audit"]["matched"], 2)
        self.assertEqual(out["claim_audit"]["issues"], [{"kind":"metric","value":"RAM 99%","sources":["E1"]}])

    def test_uncertainty_examples_code_and_nonmetric_percent_ignored(self):
        ledger = self.ledger(("document", "v1.2.3."))
        out = self.audit(ledger, "Если версия 4.5.6 [E1], обновим. Например, v5.6.7 [E1]. [E1] Скидка 20%.\n```\nv9.9.9 [E1]\n```\n`v8.8.8` [E1].")
        self.assertEqual(out["claim_audit"]["checked"], 0)

    def test_truncation_weak_sources_and_undelivered_fragments(self):
        ledger = self.ledger(("archive", "x "*7000+"v1.2.3"))
        ledger.tag("document", "v1.2.3", "Never delivered")
        out = self.audit(ledger, "v1.2.3 [E1]. v8.9.0 [E2].")
        self.assertEqual(out["claim_audit"]["skipped_truncated"], 1)
        self.assertEqual(out["claim_audit"]["weak_only_sources"], ["E1"])
        self.assertEqual(out["claim_audit"]["issues"], [])
        self.assertEqual(out["claim_audit"]["checked"], 0)
        self.assertEqual(out["status"], "warning")
        self.assertEqual(out["invalid"],["E2"])
        self.assertEqual(out["delivered_count"],1)

    def test_error_or_multiple_sources_not_treated_as_metrics(self):
        ledger = self.ledger(("archive", "RAM 90%"))
        ledger.note_tool("get_system_status", {"ram_percent": 37}, "c", 1)
        ledger.note_tool("get_system_status", {"error":"failure", "ram_percent": 37}, "c", 1)
        ledger.tool_notes()
        out = self.audit(ledger, "RAM 90% [E1] [E2]. RAM 90% [E3].")
        self.assertEqual(out["claim_audit"]["checked"], 0)
        self.assertEqual(out["claim_audit"]["weak_only_sources"], ["E3"])

    def test_no_audit_for_incomplete_or_deterministic_answer(self):
        ledger = self.ledger(("document", "v1.2.3"))
        self.assertNotIn("claim_audit", ledger.result("v9.9.9 [E1]", complete=False))
        self.assertNotIn("claim_audit", ledger.result("v9.9.9 [E1]", deterministic=True))

    def test_comparison_budget_includes_truncated_sources(self):
        ledger = self.ledger(("document", "x "*7000))
        out = self.audit(ledger, " ".join("v1.2."+str(n)+" [E1]." for n in range(50)))
        self.assertEqual(out["claim_audit"]["skipped_truncated"], 24)
        self.assertTrue(out["claim_audit"]["limited"])
        self.assertEqual(out["claim_audit"]["checked"], 0)

class DeliveredSourceTests(unittest.TestCase):
    def test_undelivered_marker_and_url_not_authorized(self):
        ledger=EvidenceLedger(required=True)
        ledger.tag("document","Secret https://example.test/hidden","not delivered",document_id=4)
        shown=ledger.tag("document","Public https://example.test/shown","delivered",document_id=5)
        ledger.render(shown)
        f=CitationFilter(ledger)
        answer=f.feed("A [E1] B [E2] https://example.test/hidden https://example.test/shown")+f.finish()
        result=ledger.result(answer)
        self.assertIn("[неизвестный источник]",answer)
        self.assertEqual(result["invalid"],["E1"])
        self.assertEqual(result["delivered_count"],1)
        self.assertEqual([x["id"] for x in result["sources"]],["E2"])
        self.assertEqual(result["unverified_links"],["https://example.test/hidden"])

    def test_local_source_attribution_does_not_issue_model_marker(self):
        ledger=EvidenceLedger(required=True)
        ledger.use_local("user","Код: AB-123","Текущий источник",chat_id="c",message_id=2)
        f=CitationFilter(ledger)
        self.assertEqual(f.feed("[E1]"),"[неизвестный источник]")
        result=ledger.result("AB-123",deterministic=True,local_extract=True)
        self.assertEqual(result["local_source_count"],1)
        self.assertEqual(result["delivered_count"],0)
        self.assertEqual(result["sources"][0]["message_id"],2)

    def test_cited_identifier_not_a_substring_or_unrelated_source(self):
        ledger=EvidenceLedger(required=True)
        ledger.render(ledger.tag("document","Код партии AB-123; идентификатор ZZ-10","source"))
        ledger.render(ledger.tag("document","Код партии AB-12","other"))
        f=CitationFilter(ledger)
        answer=f.feed("Код партии AB-12 [E1]. Идентификатор ZZ-10 [E1]. Серийный номер ZZ-11 [E1].")
        result=ledger.result(answer)
        audit=result["claim_audit"]
        self.assertEqual(audit["checked"],3)
        self.assertEqual(audit["matched"],1)
        self.assertEqual([i["value"] for i in audit["issues"]],["AB-12","ZZ-11"])

    def test_undelivered_source_not_counted_as_available_to_model(self):
        ledger=EvidenceLedger(required=True)
        ledger.tag("document","Never passed","Doc")
        result=ledger.result("No citation")
        self.assertEqual(result["status"],"no_sources")
        self.assertEqual(result["delivered_count"],0)
