import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

from eidrum.recall import keywords, select_facts, recall_lines, FACT_CHARS, RECALL_CHARS
from eidrum.storage import Store


class RecallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "recall.sqlite"
        self.store = Store(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_recall_old_chat_and_adjacent_answer_with_cyrillic(self):
        source = self.store.create()
        question = self.store.append(source["id"], "user", "Как настроить РОУТЕРЫ дома?")
        answer = self.store.append(source["id"], "assistant", "Cudy WR3000 и AmneziaWG.")
        for i in range(120):
            self.store.append(source["id"], "user", "Другая запись " + str(i))
        target = self.store.create()
        records = self.store.recall_messages(target, keywords("Что мы делали с роутером?"))
        self.assertEqual([r["id"] for r in records], [question, answer])
        self.assertEqual(len(self.store.get(source["id"])["messages"]), 122)
        self.store.delete(source["id"])
        self.assertEqual(self.store.recall_messages(target, keywords("роутер")), [])
        self.assertEqual(keywords('OR AND " * : ()'), [])

    def test_recall_scope_persists_across_character_switches(self):
        a = self.store.add_persona("A", "A", memory_mode="personal")
        b = self.store.add_persona("B", "B", memory_mode="personal")
        shared = self.store.default_persona()
        old = self.store.create(persona_profile_id=a["id"])
        secret = self.store.append(old["id"], "user", "Маркер PRIVATE_A")
        answer = self.store.append(old["id"], "assistant", "Маркер PRIVATE_ANSWER")
        # A later shared reply could quote private A, so it must not be indexed
        # as shared even though model context still includes that prior chat.
        self.store.update(old["id"], persona_profile_id=shared["id"])
        public = self.store.append(old["id"], "user", "Маркер SHARED_USER")
        derivative = self.store.append(old["id"], "assistant", "Маркер PRIVATE_DERIVATIVE")
        read = lambda chat: {r["id"] for r in self.store.recall_messages(chat, keywords("маркер"))}
        self.assertEqual(read(self.store.create()), {public})
        self.assertEqual(read(self.store.create(persona_profile_id=a["id"])), {secret, answer})
        self.assertEqual(read(self.store.create(persona_profile_id=b["id"])), set())
        self.store.update_persona(a["id"], memory_mode="mixed")
        self.assertEqual(read(self.store.create(persona_profile_id=a["id"])), {secret, answer, public})
        self.store.update_persona(a["id"], memory_mode="off")
        off = self.store.create(persona_profile_id=a["id"])
        self.store.append(off["id"], "user", "Маркер OFF")
        self.assertEqual(read(off), set())
        self.assertNotIn(derivative, read(self.store.create()))
        self.assertEqual(read(old), set())  # Without cutoff, don't duplicate same-chat context.

    def test_resume_new_chat_uses_latest_accessible_dialogue(self):
        from eidrum.recall import resume_intent
        source = self.store.create()
        self.store.append(source["id"], "user", "Закончить настройку Cudy")
        self.store.append(source["id"], "assistant", "Осталась перезагрузка")
        private = self.store.add_persona("Private", "prompt")
        private_chat = self.store.create(persona_profile_id=private["id"])
        self.store.append(private_chat["id"], "user", "Нельзя раскрывать")
        current = self.store.create()
        prompt = "Где мы остановились?"
        rec = self.store.recall_messages(current, keywords(prompt), recent_fallback=resume_intent(prompt))
        self.assertEqual([x["content"] for x in rec], ["Закончить настройку Cudy", "Осталась перезагрузка"])
        self.assertFalse(resume_intent("Привет!"))
        self.assertEqual(self.store.recall_messages(current, keywords("Привет!")), [])
        self.assertEqual(self.store.search("ПЕРЕЗАГРУЗКА")[0]["id"], source["id"])

    def test_legacy_recall_requires_explicit_scope_adoption(self):
        chat = self.store.create()
        mid = self.store.append(chat["id"], "user", "Старый парольный маркер")
        other = self.store.create()
        with self.store.connect() as db:
            db.execute("UPDATE messages SET recall_scope=NULL WHERE id=?", (mid,))
        store = Store(self.path)
        self.assertEqual(store.get(chat["id"])["legacy_recall_count"], 1)
        self.assertEqual(store.recall_messages(other, keywords("маркер")), [])
        self.assertEqual(store.adopt_legacy_recall(chat["id"]), 1)
        self.assertEqual(store.adopt_legacy_recall(chat["id"]), 0)
        self.assertEqual(store.recall_messages(other, keywords("маркер"))[0]["id"], mid)

    def test_bulk_legacy_adoption_respects_current_modes_and_existing_scopes(self):
        personal = self.store.add_persona("Private", "prompt")
        off = self.store.add_persona("Off", "prompt", memory_mode="off")
        chats = [self.store.create(), self.store.create(persona_profile_id=personal["id"]),
                 self.store.create(persona_profile_id=off["id"])]
        ids = [self.store.append(chat["id"], "user", "Маяк " + str(i)) for i, chat in enumerate(chats)]
        with self.store.connect() as db:
            db.execute("UPDATE messages SET recall_scope=NULL")
        self.assertEqual(self.store.legacy_recall_count(), 2)
        self.assertEqual(self.store.adopt_all_legacy_recall(), 2)
        self.assertEqual(self.store.adopt_all_legacy_recall(), 0)
        self.assertEqual(self.store.get(chats[2]["id"])["legacy_recall_count"], 1)
        self.assertEqual([r["id"] for r in self.store.recall_messages(
            self.store.create(), keywords("маяк"))], [ids[0]])
        self.assertEqual([r["id"] for r in self.store.recall_messages(
            self.store.create(persona_profile_id=personal["id"]), keywords("маяк"))], [ids[1]])

    def test_pre_scope_schema_archives_existing_shared_history(self):
        path = self.path.with_name("legacy.sqlite")
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE chats (id TEXT PRIMARY KEY, title TEXT NOT NULL, model TEXT NOT NULL,
                    persona TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
                CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL
                    REFERENCES chats(id) ON DELETE CASCADE, role TEXT NOT NULL, content TEXT NOT NULL,
                    created REAL NOT NULL);
                INSERT INTO chats VALUES ('old','old','mock','prompt',1,1);
                INSERT INTO messages(chat_id,role,content,created) VALUES('old','user','архивный маяк',1);
            """)
        store = Store(path)
        records = store.recall_messages(store.create(), keywords("маяк"))
        self.assertEqual(records[0]["content"], "архивный маяк")
        self.assertEqual(store.get("old")["legacy_recall_count"], 0)

    def test_unicode_scan_fallback_and_budgeted_facts(self):
        chat = self.store.create()
        self.store.append(chat["id"], "user", "ПОМНИТЬ ЛЕКЦИЮ")
        with self.store.connect() as db:
            for trigger in ("message_recall_insert", "message_recall_delete", "message_recall_update"):
                db.execute("DROP TRIGGER " + trigger)
            db.execute("DROP TABLE message_recall_fts")
        self.assertTrue(self.store.recall_messages(self.store.create(), keywords("лекцию")))
        facts = [{"content": "другое " * 2000, "category": "Общее", "persona_id": None} for _ in range(50)]
        facts.append({"content": "У меня лекция в пятницу", "category": "Расписание", "persona_id": None})
        lines = select_facts(facts, keywords("лекция"))
        self.assertIn("пятницу", lines[0])
        self.assertLessEqual(len("\n".join(lines)), FACT_CHARS)
        self.assertLessEqual(len("\n".join(recall_lines([
            {"id": i, "created": 1, "role": "user", "content": "длинный текст " * 1000}
            for i in range(50)], keywords("текст")))), RECALL_CHARS)
