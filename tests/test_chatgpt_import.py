import base64
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from eidrum.chatgpt_import import import_chatgpt_export, parse_chatgpt_export, preview_chatgpt_export
from eidrum.storage import Store
from eidrum.server import Server
from eidrum.recall import keywords
from eidrum.semantic import SemanticMemory


def fixture():
    messages = {
        "n1": {"parent": None, "message": {"id": "m1", "author": {"role": "user"},
               "create_time": 100, "content": {"content_type": "text", "parts": ["Hello EIDRUM"]}}},
        "n2": {"parent": "n1", "message": {"id": "m2", "author": {"role": "assistant"},
               "create_time": 101, "content": {"content_type": "text", "parts": ["I am ChatGPT"]}}},
        "n3": {"parent": "n2", "message": {"id": "m3", "author": {"role": "user"},
               "create_time": 102, "content": {"content_type": "text", "parts": ["Continue the project"]}}},
        "n4": {"parent": "n3", "message": {"id": "m4", "author": {"role": "assistant"},
               "create_time": 103, "content": {"content_type": "text", "parts": ["The next step is import"]}}},
        "branch": {"parent": "n1", "message": {"id": "m-alt", "author": {"role": "assistant"},
               "create_time": 99, "content": {"content_type": "text", "parts": ["An abandoned branch"]}}},
        "tool": {"parent": "n4", "message": {"id": "m-tool", "author": {"role": "tool"},
               "create_time": 104, "content": {"content_type": "text", "parts": ["hidden tool output"]}}},
    }
    return [{"id": "conversation-1", "title": "Imported project chat", "create_time": 99,
             "update_time": 104, "current_node": "tool", "mapping": messages}]


def payload(data=None):
    return json.dumps(fixture() if data is None else data).encode("utf-8")


class ChatGPTImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "chat.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def test_active_branch_and_supported_roles(self):
        parsed = parse_chatgpt_export(payload())
        self.assertEqual(len(parsed["conversations"]), 1)
        messages = parsed["conversations"][0]["messages"]
        self.assertEqual([item["content"] for item in messages], [
            "Hello EIDRUM", "I am ChatGPT", "Continue the project", "The next step is import"
        ])
        self.assertEqual(parsed["messages"], 4)

    def test_zip_preview_and_attachment_placeholder(self):
        data = fixture()
        data[0]["mapping"]["n1"]["message"]["content"]["parts"] = [
            "Hello", {"asset_pointer": "file-service://image-1"}
        ]
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("export/conversations.json", json.dumps(data))
        preview = preview_chatgpt_export(buffer.getvalue(), self.store)
        self.assertEqual(preview["conversations"], 1)
        self.assertEqual(preview["messages"], 4)
        parsed = parse_chatgpt_export(buffer.getvalue())
        self.assertIn("binary not imported", parsed["conversations"][0]["messages"][0]["content"])

    def test_multiple_numbered_json_parts_in_zip_and_separate_files(self):
        first = fixture()[0]
        second = fixture()[0]
        second["id"] = "conversation-2"
        second["title"] = "Second chat"
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("export/conversations-0001.json", json.dumps([first]))
            archive.writestr("export/conversations-0002.json", json.dumps([second]))
        parsed_zip = parse_chatgpt_export(buffer.getvalue())
        self.assertEqual(len(parsed_zip["conversations"]), 2)
        self.assertEqual(parsed_zip["messages"], 8)
        parsed_files = parse_chatgpt_export([payload([first]), payload([second])])
        self.assertEqual(len(parsed_files["conversations"]), 2)
        self.assertEqual(parsed_files["messages"], 8)

    def test_import_preserves_timestamps_speaker_and_is_idempotent(self):
        raw = payload()
        result = import_chatgpt_export(self.store, raw)
        self.assertEqual(result["imported_chats"], 1)
        self.assertEqual(result["imported_messages"], 4)
        chat = self.store.list_chats()[0]
        self.assertEqual(chat["title"], "Imported project chat")
        details = self.store.get(chat["id"])
        with self.store.connect() as db:
            created = [row[0] for row in db.execute(
                "SELECT created FROM messages WHERE chat_id=? ORDER BY id", (chat["id"],))]
        self.assertEqual(created, [100, 101, 102, 103])
        self.assertEqual(details["messages"][1]["persona_name"], "ChatGPT")
        with self.store.connect() as db:
            scope = db.execute("SELECT recall_scope FROM messages WHERE chat_id=? ORDER BY id LIMIT 1",
                               (chat["id"],)).fetchone()[0]
        self.assertEqual(scope, 0)
        new_chat = self.store.create()
        recalled = self.store.recall_messages(new_chat, keywords("Hello EIDRUM"), before_id=None, limit=8)
        self.assertTrue(any(item["content"] == "Hello EIDRUM" for item in recalled))
        repeated = import_chatgpt_export(self.store, raw)
        self.assertEqual(repeated["imported_chats"], 0)
        self.assertEqual(repeated["skipped_chats"], 1)
        self.assertEqual(len(self.store.list_chats()), 2)
        self.assertEqual(preview_chatgpt_export(raw, self.store)["already_imported"], 1)

    def test_changed_export_is_not_silently_overwritten(self):
        raw = fixture()
        import_chatgpt_export(self.store, payload(raw))
        raw[0]["title"] = "Changed title"
        result = import_chatgpt_export(self.store, payload(raw))
        self.assertEqual(result["skipped_chats"], 1)
        self.assertEqual(result["changed_exports"], 1)
        self.assertEqual(self.store.list_chats()[0]["title"], "Imported project chat")

    def test_preview_and_import_api(self):
        server = Server(self.store.path, port=0, background_workers=False)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        encoded = base64.b64encode(payload()).decode("ascii")
        try:
            def post(path, token=None, export_data=encoded):
                request = urllib.request.Request(
                    f"http://127.0.0.1:{server.server_port}{path}",
                    data=json.dumps({"data": export_data}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": server.url,
                             "X-Eidrum-Token": token or server.token}, method="POST")
                with urllib.request.urlopen(request, timeout=5) as response:
                    return json.loads(response.read().decode("utf-8"))

            preview = post("/api/import/chatgpt/preview")
            self.assertEqual(preview["conversations"], 1)
            self.assertEqual(preview["messages"], 4)
            self.assertEqual(preview["already_imported"], 0)
            result = post("/api/import/chatgpt")
            self.assertEqual(result["imported_chats"], 1)
            self.assertEqual(result["imported_messages"], 4)
            self.assertTrue(result["backup"].startswith("pre-chatgpt-import-"))
            self.assertTrue((Path(self.temp.name) / "backups" / result["backup"]).is_file())
            second = fixture()[0]
            second["id"] = "conversation-2"
            second["title"] = "Second imported chat"
            encoded_second = base64.b64encode(payload([second])).decode("ascii")
            multi_preview = post("/api/import/chatgpt/preview", export_data=[encoded, encoded_second])
            self.assertEqual(multi_preview["conversations"], 2)
            self.assertEqual(multi_preview["already_imported"], 1)
            multi_result = post("/api/import/chatgpt", export_data=[encoded, encoded_second])
            self.assertEqual(multi_result["imported_chats"], 1)
            self.assertEqual(multi_result["skipped_chats"], 1)
            self.assertEqual(post("/api/import/chatgpt/preview", export_data=[encoded, encoded_second])["already_imported"], 2)
            with self.assertRaises(urllib.error.HTTPError) as error:
                post("/api/import/chatgpt/preview", token="wrong-token")
            self.assertEqual(error.exception.code, 403)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_imported_messages_enter_semantic_index(self):
        import_chatgpt_export(self.store, payload())

        class FakeEmbeddingProvider:
            def embedding_models(self):
                return ["mock-embedding:latest"]

            def embedding_identity(self, model):
                return "mock-weights-v1"

            def embed(self, model, texts):
                return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

        index = SemanticMemory(self.store, FakeEmbeddingProvider(), threading.Lock(), autostart=False)
        try:
            index.configure("mock-embedding:latest")
            saved = index.index_batch()
            self.assertEqual(saved, 4)
            with self.store.connect() as db:
                indexed = db.execute("""SELECT count(*) FROM semantic_sources s
                    JOIN imported_conversations i ON i.chat_id=(SELECT chat_id FROM messages WHERE id=s.source_id)
                    WHERE s.kind='message' AND s.complete=1""").fetchone()[0]
            self.assertEqual(indexed, 4)
        finally:
            index.close()

    def test_invalid_export_and_invalid_conversation(self):
        with self.assertRaises(ValueError):
            parse_chatgpt_export(b"not json")
        with self.assertRaises(ValueError):
            parse_chatgpt_export(json.dumps([{"id": "empty", "mapping": {}}]).encode())


if __name__ == "__main__":
    unittest.main()
