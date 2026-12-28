import unittest
from eidrum.episodes import classify, episodes
from eidrum.storage import Store
from tempfile import TemporaryDirectory
from pathlib import Path

class EpisodeTests(unittest.TestCase):
    def test_classification(self):
        self.assertEqual(classify("Мы решили обновить проект"), "decision")
        self.assertEqual(classify("Не помогло"), "failure")
        self.assertIsNone(classify("Привет"))

    def test_scope_and_chronological_link(self):
        with TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "chat.sqlite")
            chat = store.create(persona="test")
            store.append(chat["id"], "user", "Мы решили обновить проект")
            store.append(chat["id"], "user", "Готово")
            other = store.create(persona="test")
            rows = episodes(store, other)
            self.assertEqual([r["kind"] for r in rows], ["decision", "outcome"])
            self.assertEqual(rows[1]["related_decision_id"], rows[0]["id"])
            self.assertEqual(rows[1]["relation"], "chronological_candidate")
            self.assertEqual(episodes(store, dict(other, memory_mode="off")), [])

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / "episodes.sqlite")

    def put(self, chat, text, role="user"):
        return self.store.append(chat["id"], role, text)

    def test_explicit_intent_and_conservative_classification(self):
        from eidrum.episodes import episode_intent, episode_terms
        self.assertTrue(episode_intent("Что мы решили по Cudy и чем закончилось?"))
        self.assertTrue(episode_intent("What was the outcome for Cudy?"))
        self.assertEqual(episode_terms("Что мы решили по Cudy и чем закончилось?"), ["cudy"])
        self.assertFalse(episode_intent("Как настроить Cudy?"))
        self.assertIsNone(classify("Готово?"))
        self.assertIsNone(classify("Если заработало, сообщи"))
        self.assertIsNone(classify("Не готово"))
        self.assertEqual(classify("Не заработало"), "failure")
        self.assertEqual(classify("Установили драйвер"), "action")

    def test_old_topic_and_untagged_nearby_outcomes(self):
        from eidrum.episodes import recall_episodes, episode_lines, EPISODE_CHARS
        source = self.store.create()
        decision = self.put(source, "Мы решили обновить Cudy")
        action = self.put(source, "Установили Cudy")
        failed = self.put(source, "Не помогло")
        outcome = self.put(source, "Готово", "assistant")
        for i in range(120):
            self.put(source, f"Другое сообщение {i}")
        other = self.store.create()
        unrelated = self.put(other, "Мы решили обновить Steam")
        rows = recall_episodes(self.store, self.store.create(), "Что мы решили по Cudy и чем закончилось?")
        self.assertEqual([r["id"] for r in rows], [decision, action, failed, outcome])
        self.assertNotIn(unrelated, [r["id"] for r in rows])
        self.assertEqual(rows[2]["related_decision_id"], decision)
        self.assertEqual(rows[3]["related_decision_id"], decision)
        lines, sources = episode_lines(rows)
        self.assertLessEqual(len("\n".join(lines)), EPISODE_CHARS)
        self.assertIn(f"возможное продолжение записи #{decision}", lines[-1])
        self.assertEqual([s["message_id"] for s in sources], [decision, action, failed, outcome])
        self.assertIn("EIDRUM", lines[-1])
        self.store.delete(source["id"])
        self.assertEqual(recall_episodes(self.store, self.store.create(), "Хронология Cudy"), [])

    def test_unrelated_intervening_decision_is_not_linked(self):
        from eidrum.episodes import recall_episodes
        source = self.store.create()
        wanted = self.put(source, "Мы решили обновить Cudy")
        self.put(source, "Мы решили обновить Steam")
        self.put(source, "Готово")
        rows = recall_episodes(self.store, self.store.create(), "Хронология Cudy")
        self.assertEqual([r["id"] for r in rows], [wanted])

    def test_scope_and_project_gate_including_neighbors(self):
        from eidrum.episodes import recall_episodes
        private = self.store.add_persona("Private", "private", memory_mode="personal")
        project = self.store.save_project("One")["id"]
        other_project = self.store.save_project("Two")["id"]
        visible = self.store.create(project_id=project)
        wanted = self.put(visible, "Мы решили обновить Cudy")
        # Even a nearby message must pass the immutable per-message scope gate.
        hidden = self.put(visible, "Готово PRIVATE_NEIGHBOR")
        legacy = self.put(visible, "Готово LEGACY_NEIGHBOR")
        with self.store.connect() as db:
            db.execute("UPDATE messages SET recall_scope=? WHERE id=?", (private["id"], hidden))
            db.execute("UPDATE messages SET recall_scope=NULL WHERE id=?", (legacy,))
        personal = self.store.create(project_id=project, persona_profile_id=private["id"])
        self.put(personal, "Решили обновить Cudy PRIVATE_CHAT")
        wrong_project = self.store.create(project_id=other_project)
        self.put(wrong_project, "Решили обновить Cudy OTHER_PROJECT")
        target = self.store.create(project_id=project)
        rows = recall_episodes(self.store, target, "Хронология Cudy")
        self.assertEqual([r["id"] for r in rows], [wanted])
        self.assertEqual(recall_episodes(self.store, dict(target, memory_mode="off"), "Хронология Cudy"), [])

    def test_cutoff_and_as_of_restrict_seed_and_neighbors(self):
        from eidrum.episodes import recall_episodes
        source = self.store.create()
        old = self.put(source, "Мы решили обновить Cudy")
        failure = self.put(source, "Не помогло")
        newer = self.put(source, "Cudy заработало")
        with self.store.connect() as db:
            db.execute("UPDATE messages SET created=100 WHERE id=?", (old,))
            db.execute("UPDATE messages SET created=110 WHERE id=?", (failure,))
            db.execute("UPDATE messages SET created=200 WHERE id=?", (newer,))
        for i in range(75):
            self.put(source, f"Готово Cudy {i}")
        rows = recall_episodes(self.store, self.store.create(), "Хронология Cudy", as_of=150)
        self.assertEqual([r["id"] for r in rows], [old, failure])
        rows = recall_episodes(self.store, source, "Хронология Cudy", before_id=newer, has_recent=True)
        self.assertEqual([r["id"] for r in rows], [old, failure])

    def test_context_free_resume_and_current_chat(self):
        from eidrum.episodes import recall_episodes
        source = self.store.create()
        first = self.put(source, "Решили обновить Cudy")
        second = self.put(source, "Готово")
        other = self.store.create()
        latest = self.put(other, "Решили обновить Steam")
        target = self.store.create()
        self.assertEqual([r["id"] for r in recall_episodes(self.store, target, "Где мы остановились?")], [latest])
        self.assertEqual([r["id"] for r in recall_episodes(self.store, source, "Где мы остановились?",
                                                            before_id=second+1, has_recent=True)], [first, second])

    def test_budget_keeps_explicit_event_marker_and_valid_references(self):
        from eidrum.episodes import recall_episodes, episode_lines
        source = self.store.create()
        decision = self.put(source, "Cudy " + "текст " * 100 + "решили обновить")
        self.put(source, "Готово")
        rows = recall_episodes(self.store, self.store.create(), "Хронология Cudy")
        lines, sources = episode_lines(rows, 250)
        self.assertLessEqual(sum(len(x)+1 for x in lines), 250)
        self.assertIn("решили", lines[0])
        self.assertEqual(sources[0]["message_id"], decision)
        self.assertEqual(len(lines), len(sources))
        self.assertEqual(episode_lines(rows, 10), ([], []))

    def test_persistent_episode_sources_and_legacy_migration(self):
        from eidrum.server import create_backup_bytes, restore_backup_bytes
        source = self.store.create()
        message = self.put(source, "Решили обновить Cudy")
        result = self.put(source, "Готово")
        target = self.store.create()
        refs = [{"chat_id": source["id"], "message_id": message, "kind": "decision", "related_decision_id": None},
                {"chat_id": source["id"], "message_id": result, "kind": "outcome", "related_decision_id": message}]
        self.store.append(target["id"], "assistant", "Ответ", episode_sources=refs)
        archive = create_backup_bytes(self.store)
        self.store.delete(target["id"])
        restore_backup_bytes(self.store, archive)
        self.assertEqual(self.store.get(target["id"])["messages"][-1]["episode_sources"], refs)
        with self.store.connect() as db:
            db.execute("ALTER TABLE messages DROP COLUMN episode_sources")
        self.store = Store(self.store.path)
        self.assertEqual(self.store.get(target["id"])["messages"][-1]["episode_sources"], [])

    def test_unicode_no_fts_fallback(self):
        from eidrum.episodes import recall_episodes
        source = self.store.create()
        first = self.put(source, "Решили обновить РОУТЕР")
        second = self.put(source, "Готово")
        with self.store.connect() as db:
            for trigger in ("message_recall_insert", "message_recall_delete", "message_recall_update"):
                db.execute("DROP TRIGGER " + trigger)
            db.execute("DROP TABLE message_recall_fts")
        rows = recall_episodes(self.store, self.store.create(), "Хронология роутера")
        self.assertEqual([r["id"] for r in rows], [first, second])


class EpisodeApiTests(unittest.TestCase):
    def setUp(self):
        from test_app import Tests
        self.fixture = Tests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.store = self.fixture.server.store

    def test_chronology_reaches_model_and_persists_only_actual_sources(self):
        import json
        source = self.store.create(model="mock:8b")
        decision = self.store.append(source["id"], "user", "Мы решили обновить Cudy")
        result = self.store.append(source["id"], "assistant", "Готово")
        target = self.store.create(model="mock:8b")
        frames = [json.loads(line) for line in self.fixture.call("/api/chats/"+target["id"]+"/send", "POST",
                  {"message": "Что мы решили по Cudy и чем закончилось?", "model": "mock:8b"}, raw=True).splitlines()]
        done = next(f for f in frames if f["type"] == "done")
        refs = done["episode_sources"]
        self.assertEqual([r["message_id"] for r in refs], [decision, result])
        self.assertEqual(refs[-1]["related_decision_id"], decision)
        self.assertNotIn("text", refs[0])
        system = self.fixture.provider.last_messages[0]["content"]
        self.assertIn("ХРОНОЛОГИЯ СОБЫТИЙ", system)
        self.assertIn("не доказанную причину", system)
        self.assertIn("АРХИВ ДИАЛОГОВ", system)
        self.assertIn(f"возможное продолжение записи #{decision}", system)
        self.assertEqual(self.store.get(target["id"])["messages"][-1]["episode_sources"], refs)

    def test_no_episode_injection_on_ordinary_question_or_memory_off(self):
        import json
        source = self.store.create(model="mock:8b")
        self.store.append(source["id"], "user", "Мы решили обновить Cudy")
        self.store.append(source["id"], "assistant", "Готово")
        off_persona = self.store.add_persona("Без памяти", "prompt", memory_mode="off")
        for target, prompt in ((self.store.create(model="mock:8b"), "Как настроить Cudy?"),
                               (self.store.create(model="mock:8b", persona_profile_id=off_persona["id"]), "Хронология Cudy")):
            frames = [json.loads(line) for line in self.fixture.call("/api/chats/"+target["id"]+"/send", "POST",
                      {"message": prompt, "model": "mock:8b"}, raw=True).splitlines()]
            self.assertNotIn("episode_sources", next(f for f in frames if f["type"] == "done"))
            self.assertNotIn("ХРОНОЛОГИЯ СОБЫТИЙ", self.fixture.provider.last_messages[0]["content"])
