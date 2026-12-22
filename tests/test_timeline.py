import sqlite3
from contextlib import closing
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from eidrum.storage import Store
from eidrum.timeline import split_remember, temporal_query, timeline_lines
from eidrum.recall import keywords, select_facts
from eidrum.semantic import SemanticMemory
from test_semantic import FakeEmbeddingProvider
from eidrum.server import create_backup_bytes, restore_backup_bytes


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "memory.sqlite")

    def tearDown(self):
        self.temp.cleanup()

    def test_keyed_update_history_and_as_of(self):
        with patch("eidrum.storage.time.time",return_value=100):
            fact = self.store.add_memory("Старое значение","Общее",fact_key="  Основной ПК ")
        with patch("eidrum.storage.time.time",return_value=200):
            second = self.store.add_memory("Новое значение","Общее",fact_key="основной ПК")
        self.assertEqual(second["id"],fact["id"])
        self.assertEqual(second["fact_key"],"основной пк")
        self.assertEqual(second["valid_from"],200)
        hist = self.store.memory_history(fact["id"])
        self.assertEqual(hist["versions"][0]["content"],"Старое значение")
        self.assertEqual(hist["versions"][0]["valid_until"],200)
        chat = self.store.create()
        self.assertEqual(self.store.memories_for_chat(chat)[0]["content"],"Новое значение")
        self.assertEqual([x["content"] for x in self.store.memory_timeline_for_chat(chat,[],150)],["Старое значение"])
        self.assertEqual([x["content"] for x in self.store.memory_timeline_for_chat(chat,[],200)],["Новое значение"])
        self.assertEqual(self.store.memory_timeline_for_chat(chat,[],99),[])
        with patch("eidrum.storage.time.time",return_value=300):
            self.store.add_memory("Новое значение","Общее",fact_key="основной пк")
        self.assertEqual(len(self.store.memory_history(fact["id"])["versions"]),1)

    def test_retirement_gap_and_restore_conflict(self):
        with patch("eidrum.storage.time.time",return_value=100):
            fact = self.store.add_memory("Мотоцикл Bajaj",fact_key="мотоцикл")
        with patch("eidrum.storage.time.time",return_value=200):
            self.store.retire_memory(fact["id"])
        chat = self.store.create()
        self.assertEqual(self.store.memories_for_chat(chat),[])
        self.assertTrue(self.store.retired_memory_notices(chat,keywords("мотоцикл")))
        self.assertEqual(self.store.memory_timeline_for_chat(chat,[],250),[])
        with patch("eidrum.storage.time.time",return_value=300):
            self.store.retire_memory(fact["id"],restore=True)
        self.assertEqual(self.store.memories_for_chat(chat)[0]["valid_from"],300)
        self.assertEqual(self.store.memory_timeline_for_chat(chat,[],250),[])
        self.assertEqual(self.store.memory_timeline_for_chat(chat,[],150)[0]["content"],"Мотоцикл Bajaj")
        self.store.retire_memory(fact["id"])
        self.store.add_memory("Другой мотоцикл",fact_key="мотоцикл")
        with self.assertRaises(ValueError):
            self.store.retire_memory(fact["id"],restore=True)
        self.store.delete_memory(fact["id"])
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM memory_revisions WHERE memory_id=?", (fact["id"],)).fetchone()[0],0)

    def test_scope_and_stale_suggestion(self):
        shared = self.store.add_memory("Старое место",fact_key="место проживания")
        p = self.store.add_persona("NPC","инструкция")
        private = self.store.add_memory("ЛИЧНОЕ",persona_id=p["id"],fact_key="место проживания")
        proposal = self.store.suggest_memory("Новое место",fact_key="место проживания")
        self.assertEqual(self.store.list_memory_suggestions()[0]["previous_content"],"Старое место")
        self.store.update_memory(shared["id"],content="Другой факт")
        self.assertEqual(self.store.list_memory_suggestions()[0]["stale"],1)
        with self.assertRaises(ValueError):
            self.store.approve_memory_suggestion(proposal["id"])
        self.store.reject_memory_suggestion(proposal["id"])
        proposal = self.store.suggest_memory("Новое место",fact_key="место проживания")
        approved=self.store.approve_memory_suggestion(proposal["id"])
        self.assertEqual(approved["id"],shared["id"])
        self.assertEqual(self.store.memory_history(private["id"])["current"]["content"],"ЛИЧНОЕ")
        self.store.update_memory(private["id"],content="ЛИЧНОЕ 2")
        public=self.store.memory_timeline_for_chat(self.store.create(),[])
        self.assertFalse(any("ЛИЧНОЕ" in row["content"] for row in public))
        personal=self.store.memory_timeline_for_chat(self.store.create(persona_profile_id=p["id"]),[])
        self.assertTrue(all("ЛИЧНОЕ" in row["content"] for row in personal))
        p=self.store.update_persona(p["id"],memory_mode="off")
        self.assertEqual(self.store.memory_timeline_for_chat(self.store.create(persona_profile_id=p["id"]),[]),[])

    def test_semantic_retirement_excludes_old_fact_and_restore_reindexes(self):
        fact=self.store.add_memory("Кошка Снежинка",fact_key="питомец")
        index=SemanticMemory(self.store,FakeEmbeddingProvider(),threading.Lock(),autostart=False)
        index.configure("mock-embedding:latest")
        while index.index_batch():pass
        chat=self.store.create()
        with patch("eidrum.semantic.ram_pressure",return_value=False):
            self.assertIn(fact["id"],index.search(chat,"хвостатая",None)[1])
            self.store.retire_memory(fact["id"])
            self.assertEqual(index.status()["chunks"],0)
            self.assertEqual(index.status()["total"],0)
            self.assertEqual(index.search(chat,"хвостатая",None)[1],{})
            self.store.retire_memory(fact["id"],restore=True)
            while index.index_batch():pass
            self.assertIn(fact["id"],index.search(chat,"хвостатая",None)[1])
        index.close()

    def test_backup_keeps_versions_and_legacy_migration(self):
        fact=self.store.add_memory("Старое",fact_key="проект")
        self.store.update_memory(fact["id"],content="Новое")
        archive=create_backup_bytes(self.store)
        self.store.delete_memory(fact["id"])
        restore_backup_bytes(self.store,archive)
        self.assertEqual(self.store.memory_history(fact["id"])["versions"][0]["content"],"Старое")
        legacy=Path(self.temp.name)/"legacy.sqlite"
        with closing(sqlite3.connect(legacy)) as db, db:
            db.executescript("""
                CREATE TABLE memories(id INTEGER PRIMARY KEY AUTOINCREMENT,content TEXT NOT NULL,category TEXT NOT NULL DEFAULT 'Общее',created REAL NOT NULL,updated REAL NOT NULL);
                INSERT INTO memories(content,created,updated) VALUES('Старое без версий',100,200);
            """)
        migrated=Store(legacy)
        row=migrated.list_memories()[0]
        self.assertEqual(row["valid_from"],200)
        self.assertEqual(row["fact_key"],"")
        self.assertEqual(migrated.memory_history(row["id"])["versions"],[])

    def test_temporal_parser(self):
        self.assertEqual(split_remember("  Имя = Шунт"),("имя","Шунт"))
        self.assertEqual(split_remember("запись без ключа"),("","запись без ключа"))
        self.assertEqual(split_remember("x=1"),("","x=1"))
        self.assertTrue(temporal_query("Где я жил раньше?")[0])
        self.assertIsNotNone(temporal_query("По состоянию на 01.12.2026")[1])
        self.assertEqual(temporal_query("Какой у меня автомобиль?"),(False,None))
