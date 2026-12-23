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
