import json
import tempfile
import unittest
from pathlib import Path

from eidrum.conflicts import conflict_lines,correction_candidate,revision_watch
from eidrum.recall import keywords
from eidrum.server import create_backup_bytes,restore_backup_bytes
from eidrum.storage import Store
import test_app


class ConflictTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.temp.name)/"conflicts.sqlite")

    def tearDown(self):
        self.temp.cleanup()

    def test_revision_exact_match_and_non_conflicts(self):
        c=self.store.create()
        fact=self.store.add_memory("RTX 3060 Ti",fact_key="видеокарта",source_chat=c["id"])
        self.store.update_memory(fact["id"],content="RTX 4070 Ti")
        watches=revision_watch(self.store,c,keywords("Какая видеокарта?"))
        self.assertEqual(len(watches),1)
        evidence=[{"text":"Моя видеокарта RTX 3060 Ti","label":"запись #1","chat_id":c["id"],"message_id":1}]
        lines,refs=conflict_lines(watches,evidence)
        self.assertIn("RTX 3060 Ti",lines[0]);self.assertIn("RTX 4070 Ti",lines[0])
        self.assertEqual(refs[0]["fact_id"],fact["id"])
        self.assertEqual(refs[0]["sources"][0]["message_id"],1)
        self.assertEqual(conflict_lines(watches,[{"text":"RTX 3060 Titanium","label":"запись #2"}]),([],[]))
        self.assertEqual(conflict_lines(watches,[{"text":"RTX 3060 Ti → RTX 4070 Ti","label":"запись #3"}]),([],[]))
        self.assertEqual(conflict_lines(watches,evidence,10),([],[]))
        self.assertEqual(revision_watch(self.store,c,keywords("кошка")),[])

    def test_scope_and_project_override(self):
        project=self.store.save_project("A")["id"]
        other=self.store.save_project("B")["id"]
        private=self.store.add_persona("Private","private")
        shared=self.store.add_memory("BOX_OLD",fact_key="коробка")
        self.store.update_memory(shared["id"],content="BOX_NEW")
        local=self.store.add_memory("LOCAL_OLD",fact_key="коробка",project_id=project)
        self.store.update_memory(local["id"],content="LOCAL_NEW")
        hidden=self.store.add_memory("SECRET_OLD",fact_key="коробка",project_id=project,persona_id=private["id"])
        self.store.update_memory(hidden["id"],content="SECRET_NEW")
        terms=keywords("коробка")
        self.assertEqual([x["old"] for x in revision_watch(self.store,self.store.create(project_id=project),terms)],["LOCAL_OLD"])
        self.assertEqual([x["old"] for x in revision_watch(self.store,self.store.create(project_id=other),terms)],["BOX_OLD"])
        self.assertEqual([x["old"] for x in revision_watch(self.store,self.store.create(project_id=project,persona_profile_id=private["id"]),terms)],["SECRET_OLD"])
        self.store.update_persona(private["id"],memory_mode="off")
        self.assertEqual(revision_watch(self.store,self.store.create(project_id=project,persona_profile_id=private["id"]),terms),[])

    def test_correction_explicit_known_key_and_approval(self):
        c=self.store.create()
        fact=self.store.add_memory("OLD-123",fact_key="код стенда",category="Техника")
        self.assertEqual(correction_candidate(self.store,c,"Поправка: код стенда = NEW-456"),("NEW-456","Техника","код стенда"))
        for prompt in ("код стенда = NEW-456","поправка: несуществующий ключ = NEW","теперь код стенда = OLD-123","поправка: код стенда = NEW?"):
            self.assertIsNone(correction_candidate(self.store,c,prompt))
        proposal=self.store.suggest_memory(*("NEW-456","Техника"),fact_key="код стенда")
        self.assertEqual(self.store.memory_history(fact["id"])["current"]["content"],"OLD-123")
        self.store.approve_memory_suggestion(proposal["id"])
        self.assertEqual(self.store.memory_history(fact["id"])["current"]["content"],"NEW-456")

    def test_short_or_ambiguous_values_and_legacy_migration(self):
        c=self.store.create()
        fact=self.store.add_memory("RTX 3060",fact_key="видеокарта")
        self.store.update_memory(fact["id"],content="RTX 3060 Ti")
        self.assertEqual(revision_watch(self.store,c,keywords("видеокарта")),[])
        with self.store.connect() as db:
            db.execute("ALTER TABLE messages DROP COLUMN memory_conflicts")
        self.store=Store(self.store.path)
        self.store.append(c["id"],"user","проверка")
        self.assertEqual(self.store.get(c["id"])["messages"][-1]["memory_conflicts"],[])


class ConflictApiTests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_app.Tests()
        self.fixture.setUp()
        self.store=self.fixture.server.store

    def tearDown(self):
        self.fixture.tearDown()

    def send(self,c,question):
        frames=[json.loads(line) for line in self.fixture.call("/api/chats/"+c["id"]+"/send","POST",
                {"message":question,"model":"mock:8b"},raw=True).splitlines()]
        return next(f for f in frames if f["type"]=="done"),self.fixture.provider.last_messages[0]["content"]

    def test_stale_context_warning_and_history_preserved(self):
        a,b=[self.store.create(model="mock:8b") for _ in range(2)]
        mid=self.store.append(a["id"],"user","Мой компьютер: RTX 3060 Ti.")
        fact=self.store.add_memory("RTX 3060 Ti",fact_key="компьютер")
        self.store.update_memory(fact["id"],content="RTX 4070 Ti")
        done,system=self.send(b,"Какой у меня компьютер?")
        self.assertIn("ВОЗМОЖНЫЕ УСТАРЕВШИЕ УПОМИНАНИЯ",system)
        self.assertIn("RTX 4070 Ti",system)
        self.assertEqual(done["memory_conflicts"][0]["sources"][0]["message_id"],mid)
        self.assertEqual(self.store.get(b["id"])["messages"][-1]["memory_conflicts"],done["memory_conflicts"])
        self.assertIn("RTX 3060 Ti",self.store.get(a["id"])["messages"][0]["content"])
        archive=create_backup_bytes(self.store)
        self.store.delete(b["id"])
        # Backup restore is serialized with the actual worker maintenance lock.
        with self.fixture.server.summary_lock,self.fixture.server.gpu_lock:
            restore_backup_bytes(self.store,archive)
        self.assertEqual(self.store.get(b["id"])["messages"][-1]["memory_conflicts"],done["memory_conflicts"])
        historical,system=self.send(self.store.create(model="mock:8b"),"Какой компьютер был раньше?")
        self.assertNotIn("memory_conflicts",historical)
        self.assertIn("ХРОНОЛОГИЯ СОХРАНЁННЫХ ФАКТОВ",system)

    def test_pending_user_correction_not_auto_applied(self):
        c=self.store.create(model="mock:8b")
        fact=self.store.add_memory("PILOT-OLD",fact_key="код проекта")
        done,system=self.send(c,"Поправка: код проекта = PILOT-NEW")
        self.assertIn("memory_correction_pending",done)
        self.assertIn("ещё не изменён",system)
        self.assertEqual(self.store.memory_history(fact["id"])["current"]["content"],"PILOT-OLD")
        pending=self.store.list_memory_suggestions()[0]
        self.assertEqual(pending["content"],"PILOT-NEW")
        self.assertEqual(pending["target_id"],fact["id"])
        self.store.approve_memory_suggestion(pending["id"])
        self.assertEqual(self.store.memory_history(fact["id"])["current"]["content"],"PILOT-NEW")


if __name__=="__main__":
    unittest.main()
