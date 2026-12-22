import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eidrum.brand import PRODUCT_NAME, PRE_REBRAND_NAME, default_data_path, voice_model_path
from eidrum.storage import DEFAULT_PERSONA, Store


class BrandMigrationTests(unittest.TestCase):
    def test_move_default_data_without_overwriting(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            old = root / PRE_REBRAND_NAME
            old.mkdir()
            (old / "chat.sqlite3").write_bytes(b"existing data")
            new = default_data_path(root, migrate=True)
            self.assertEqual(new, root / PRODUCT_NAME)
            self.assertEqual((new / "chat.sqlite3").read_bytes(), b"existing data")
            self.assertFalse(old.exists())
            old.mkdir()
            (old / "chat.sqlite3").write_bytes(b"second installation")
            self.assertEqual(default_data_path(root, migrate=True), new)
            self.assertTrue(old.exists())
            self.assertEqual((new / "chat.sqlite3").read_bytes(), b"existing data")

    def test_upgrade_current_schema_and_attachment(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            old = root / PRE_REBRAND_NAME
            store = Store(old / "chat.sqlite3")
            chat = store.create()
            store.append(chat["id"], "assistant", "Existing message")
            attachments = old / "attachments"
            attachments.mkdir()
            file = attachments / "abcdef.txt"
            file.write_text("data")
            item = store.add_attachment(chat["id"], "file.txt", "text/plain", file)
            with store.connect() as db:
                db.execute("UPDATE persona_profiles SET persona=?", (DEFAULT_PERSONA.replace(PRODUCT_NAME, PRE_REBRAND_NAME),))
                db.execute("UPDATE chats SET persona=?,persona_name=?", (DEFAULT_PERSONA.replace(PRODUCT_NAME, PRE_REBRAND_NAME), PRE_REBRAND_NAME))
                db.execute("UPDATE messages SET persona_name=? WHERE role='assistant'", (PRE_REBRAND_NAME,))
            new = default_data_path(root, migrate=True)
            renamed = Store(new / "chat.sqlite3")
            updated = renamed.get(chat["id"])
            self.assertEqual(updated["persona_name"], PRODUCT_NAME)
            self.assertEqual(updated["persona"], DEFAULT_PERSONA)
            self.assertEqual(updated["messages"][0]["persona_name"], PRODUCT_NAME)
            self.assertEqual(updated["messages"][0]["content"], "Existing message")
            self.assertEqual(renamed.default_persona()["persona"], DEFAULT_PERSONA)
            record = renamed.get_attachments(chat["id"], [item["id"]])[0]
            self.assertEqual(Path(record["path"]).read_text(), "data")
            self.assertEqual(Path(record["path"]).parent, new / "attachments")

    def test_voice_env_prefers_new_setting(self):
        with patch.dict(os.environ, {PRE_REBRAND_NAME + "_VOSK_MODEL": "legacy", "EIDRUM_VOSK_MODEL": "current"}, clear=True):
            self.assertEqual(voice_model_path(Path(".")), Path("current"))
        with patch.dict(os.environ, {PRE_REBRAND_NAME + "_VOSK_MODEL": "legacy"}, clear=True):
            self.assertEqual(voice_model_path(Path(".")), Path("legacy"))
