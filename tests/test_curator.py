import json
import re
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from eidrum.curator import MemoryCurator, curate, migrate_curator_schema, transcript, validate_candidates
from eidrum.provider import ModelProvider
from eidrum.server import Server


class CuratorProvider(ModelProvider):
    def __init__(self, candidate=None):
        self.candidate = candidate or {}
        self.calls = 0
        self.last_messages = None

    def models(self):
        return ["mock:8b"]

    def stream(self, model, messages, tools=None):
        self.calls += 1
        self.last_messages = list(messages)
        yield {"message": {"content": json.dumps({"memories": [self.candidate]}, ensure_ascii=False)}, "done": True}


class CuratorTests(unittest.TestCase):
    def test_transcript_is_bounded_and_sources_only_user_messages(self):
        rows = [{"id": 1, "role": "user", "content": "A durable preference."},
                {"id": 2, "role": "assistant", "content": "Acknowledged."},
                {"id": 3, "role": "tool", "content": "Do not include."}]
        text, sources = transcript(rows)
        self.assertIn("[1] USER:", text)
        self.assertIn("[2] ASSISTANT:", text)
        self.assertNotIn("Do not include", text)
        self.assertEqual(sources, {1: "A durable preference."})

    def test_validation_requires_user_evidence_and_confidence(self):
        sources = {1: "I prefer concise answers and dark interfaces.",
                   2: "My password is hunter2."}
        raw = [
            {"content": "Prefers concise answers", "category": "preference", "key": "",
             "source_message_id": 1, "evidence_quote": "I prefer concise answers", "confidence": .91},
            {"content": "Invented fact", "category": "profile", "key": "",
             "source_message_id": 99, "evidence_quote": "I live in Oslo", "confidence": .99},
            {"content": "Unsupported fact", "category": "profile", "key": "",
             "source_message_id": 1, "evidence_quote": "I live in Oslo", "confidence": .99},
            {"content": "Low confidence", "category": "profile", "key": "",
             "source_message_id": 1, "evidence_quote": "I prefer concise answers", "confidence": .4},
            {"content": "Password is hunter2", "category": "profile", "key": "",
             "source_message_id": 2, "evidence_quote": "My password is hunter2", "confidence": .99},
        ]
        result = validate_candidates(raw, sources)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["source_message_id"], 1)
        self.assertEqual(result[0]["origin"], "model")

    def test_validation_rejects_one_off_reactions_and_requests(self):
        sources={1:"\u044d\u0442\u043e \u043d\u0435 \u0441\u043c\u0435\u0448\u043d\u043e",2:"\u043e\u0431\u044a\u044f\u0441\u043d\u0438 \u0435\u0433\u043e \u0441\u043c\u044b\u0441\u043b",3:"\u0435\u0449\u0435 \u0430\u043d\u0435\u043a\u0434\u043e\u0442"}
        raw=[]
        for mid,quote in sources.items():
            raw.append({"content":"A durable preference", "category":"preference", "key":"",
                        "source_message_id":mid,"evidence_quote":quote,"confidence":.99})
        self.assertEqual(validate_candidates(raw,sources),[])

    def test_russian_durable_fallback_keeps_preferences_and_project_decisions_only(self):
        class EmptyProvider(CuratorProvider):
            def stream(self,model,messages,tools=None):
                self.last_messages=list(messages)
                yield {"message":{"content":'{"memories":[]}'},"done":True}
        messages=[
            {"id":1,"role":"user","content":"\u042f \u043f\u0440\u0435\u0434\u043f\u043e\u0447\u0438\u0442\u0430\u044e \u043a\u0440\u0430\u0442\u043a\u0438\u0435 \u043e\u0442\u0432\u0435\u0442\u044b \u0438 \u0442\u0451\u043c\u043d\u044b\u0435 \u0438\u043d\u0442\u0435\u0440\u0444\u0435\u0439\u0441\u044b."},
            {"id":2,"role":"user","content":"\u041f\u0440\u043e\u0435\u043a\u0442 \u043f\u0435\u0440\u0435\u0438\u043c\u0435\u043d\u043e\u0432\u044b\u0432\u0430\u0435\u043c \u0432 EIDRUM."},
            {"id":3,"role":"user","content":"\u042d\u0442\u043e \u043d\u0435 \u0441\u043c\u0435\u0448\u043d\u043e."},
            {"id":4,"role":"user","content":"\u041e\u0431\u044a\u044f\u0441\u043d\u0438 \u0435\u0433\u043e \u0441\u043c\u044b\u0441\u043b."},
        ]
        result=curate(EmptyProvider(),"mock:8b",messages)
        self.assertEqual(len(result),2)
        self.assertEqual([item["category"] for item in result],["\u041f\u0440\u0435\u0434\u043f\u043e\u0447\u0442\u0435\u043d\u0438\u0435","\u041f\u0440\u043e\u0435\u043a\u0442"])
        self.assertEqual([item["source_message_id"] for item in result],[1,2])

    def test_validation_rejects_transient_praise_of_single_reply(self):
        sources={1:"I like this joke.",2:"\u041c\u043d\u0435 \u043d\u0440\u0430\u0432\u0438\u0442\u0441\u044f \u044d\u0442\u0430 \u0448\u0443\u0442\u043a\u0430."}
        raw=[{"content":"A lasting preference","category":"preference","key":"",
              "source_message_id":mid,"evidence_quote":quote,"confidence":.99}
             for mid,quote in sources.items()]
        self.assertEqual(validate_candidates(raw,sources),[])

    def test_validation_rejects_broad_first_person_and_one_off_wants(self):
        sources={1:"I want a joke.",2:"\u042f \u0445\u043e\u0447\u0443 \u0430\u043d\u0435\u043a\u0434\u043e\u0442.",3:"\u041c\u043d\u0435 \u043e\u0431\u044a\u044f\u0441\u043d\u0438 \u044d\u0442\u043e."}
        raw=[{"content":"A durable preference","category":"preference","key":"",
              "source_message_id":mid,"evidence_quote":quote,"confidence":.99}
             for mid,quote in sources.items()]
        self.assertEqual(validate_candidates(raw,sources),[])

    def test_fallback_preserves_multiple_facts_from_one_message(self):
        class EmptyProvider(CuratorProvider):
            def stream(self,model,messages,tools=None):
                self.last_messages=list(messages)
                yield {"message":{"content":'{"memories":[]}'},"done":True}
        source="I prefer concise answers. The project is named EIDRUM."
        result=curate(EmptyProvider(),"mock:8b",[{"id":1,"role":"user","content":source}])
        self.assertEqual(len(result),2)
        self.assertEqual([x["category"] for x in result],["Предпочтение","Проект"])

    def test_fallback_survives_local_inference_failure(self):
        class BrokenProvider(CuratorProvider):
            def stream(self,model,messages,tools=None):
                raise RuntimeError("Ollama temporarily unavailable")
        result=curate(BrokenProvider(),"mock:8b",[
            {"id":1,"role":"user","content":"I prefer concise answers."}
        ])
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["evidence_quote"],"I prefer concise answers.")

    def test_fallback_runs_without_a_general_model(self):
        class EmbeddingOnly(CuratorProvider):
            def models(self): return ["embeddinggemma:latest","qwen2.5vl:3b"]
        from eidrum.storage import Store
        temp=tempfile.TemporaryDirectory(); store=Store(Path(temp.name)/"memory.sqlite")
        with store.connect() as db: migrate_curator_schema(db)
        worker=MemoryCurator(store,EmbeddingOnly(),threading.Lock(),set(),autostart=False)
        try:
            self.assertIsNone(worker.select_model("qwen2.5vl:3b"))
        finally:
            worker.close(); temp.cleanup()
        result=curate(None,None,[{"id":1,"role":"user","content":"I prefer concise answers."}])
        self.assertEqual(len(result),1)

    def test_background_curator_rotates_between_chats(self):
        from eidrum.storage import Store
        temp=tempfile.TemporaryDirectory(); store=Store(Path(temp.name)/"memory.sqlite")
        with store.connect() as db: migrate_curator_schema(db)
        first=store.create(model="mock:8b"); second=store.create(model="mock:8b")
        store.append(first["id"],"user","I prefer concise answers.")
        store.append(second["id"],"user","I prefer dark interfaces.")
        worker=MemoryCurator(store,CuratorProvider(),threading.Lock(),set(),autostart=False)
        try:
            first_row=worker._pending_chat()
            with store.connect() as db:
                db.execute("INSERT INTO curator_state(chat_id,last_message_id,processed) VALUES(?,?,?)",
                           (first_row["id"],first_row["newest"],100.0))
            next_row=worker._pending_chat()
            self.assertNotEqual(first_row["id"],next_row["id"])
        finally:
            worker.close(); temp.cleanup()

    def test_curate_calls_local_provider_and_closes_stream(self):
        class ClosingStream:
            def __init__(self, candidate):
                self.candidate = candidate
                self.closed = False
            def __iter__(self):
                yield {"message": {"content": json.dumps({"memories": [self.candidate]})}, "done": True}
            def close(self):
                self.closed = True
        class Provider(CuratorProvider):
            def stream(self, model, messages, tools=None):
                self.last_messages = list(messages)
                self.stream_instance = ClosingStream(self.candidate)
                return self.stream_instance
        candidate = {"content": "Prefers concise answers", "category": "preference", "key": "",
                     "source_message_id": 1, "evidence_quote": "I prefer concise answers", "confidence": .9}
        provider = Provider(candidate)
        result = curate(provider, "mock:8b", [{"id": 1, "role": "user", "content": "I prefer concise answers."}])
        self.assertEqual(len(result), 1)
        self.assertTrue(provider.stream_instance.closed)
        self.assertIn("long-term memory curator", provider.last_messages[0]["content"])

    def test_background_curator_prefers_text_model_over_vision_model(self):
        class Models(CuratorProvider):
            def models(self): return ["qwen2.5vl:3b","huihui_ai/qwen3-abliterated:8b","dolphin3:8b","embeddinggemma:latest"]
        from eidrum.storage import Store
        temp=tempfile.TemporaryDirectory(); store=Store(Path(temp.name)/"memory.sqlite")
        with store.connect() as db: migrate_curator_schema(db)
        worker=MemoryCurator(store,Models(),threading.Lock(),set(),autostart=False)
        try:
            self.assertEqual(worker.select_model("qwen2.5vl:3b"),"huihui_ai/qwen3-abliterated:8b")
            self.assertEqual(worker.select_model("dolphin3:8b"),"dolphin3:8b")
        finally:
            worker.close(); temp.cleanup()

    def test_background_curator_creates_reviewable_suggestions_incrementally(self):
        from eidrum.storage import Store
        temp=tempfile.TemporaryDirectory()
        store=Store(Path(temp.name)/"memory.sqlite")
        with store.connect() as db: migrate_curator_schema(db)
        chat=store.create(model="mock:8b")
        quote="I prefer concise, direct answers."
        message_id=store.append(chat["id"],"user",quote)
        candidate={"content":"Prefers concise, direct answers","category":"preference","key":"",
                   "source_message_id":message_id,"evidence_quote":quote,"confidence":.94}
        provider=CuratorProvider(candidate)
        worker=MemoryCurator(store,provider,threading.Lock(),set(),autostart=False)
        try:
            self.assertTrue(worker.process_one())
            suggestions=store.list_memory_suggestions()
            self.assertEqual(len(suggestions),1)
            self.assertEqual(suggestions[0]["source_message_id"],message_id)
            self.assertEqual(store.list_memories(),[])
            self.assertFalse(worker.process_one())
            self.assertEqual(worker.status()["pending_chats"],0)
        finally:
            worker.close(); temp.cleanup()

    def test_background_curator_skips_disabled_memory_scope(self):
        from eidrum.storage import Store
        temp=tempfile.TemporaryDirectory()
        store=Store(Path(temp.name)/"memory.sqlite")
        with store.connect() as db: migrate_curator_schema(db)
        persona=store.add_persona("No Memory","private",memory_mode="off")
        chat=store.create(model="mock:8b",persona_profile_id=persona["id"])
        store.append(chat["id"],"user","I prefer concise, direct answers.")
        provider=CuratorProvider()
        worker=MemoryCurator(store,provider,threading.Lock(),set(),autostart=False)
        try:
            self.assertTrue(worker.process_one())
            self.assertEqual(provider.calls,0)
            self.assertEqual(worker.status()["pending_chats"],0)
            self.assertEqual(store.list_memory_suggestions(),[])
        finally:
            worker.close(); temp.cleanup()

    def test_api_saves_reviewable_evidence_and_never_auto_approves(self):
        self.temp = tempfile.TemporaryDirectory()
        quote = "I prefer concise, direct answers."
        candidate = {"content": "Prefers concise, direct answers", "category": "preference", "key": "",
                     "source_message_id": 1, "evidence_quote": quote, "confidence": .94}
        provider = CuratorProvider(candidate)
        server = Server(Path(self.temp.name) / "memory.sqlite", provider)
        # This tests the explicit curator API, not concurrent graph indexing.
        # The idle background graph otherwise briefly acquires the same GPU
        # lock and can nondeterministically return HTTP 409.
        server.knowledge.close()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            chat = server.store.create(model="mock:8b")
            message_id = server.store.append(chat["id"], "user", quote)
            candidate["source_message_id"] = message_id
            def post(chat_id):
                request = Request(server.url + "/api/memory/curate",
                    data=json.dumps({"chat_id": chat_id}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": server.url,
                             "X-Eidrum-Token": server.token}, method="POST")
                with urlopen(request, timeout=5) as response:
                    return json.loads(response.read().decode("utf-8"))
            result = post(chat["id"])
            self.assertEqual((result["candidates"], result["added"], result["duplicates"]), (1, 1, 0))
            self.assertEqual(server.store.list_memories(), [])
            suggestion = server.store.list_memory_suggestions()[0]
            self.assertEqual(suggestion["source_message_id"], message_id)
            self.assertEqual(suggestion["evidence_quote"], quote)
            self.assertEqual(suggestion["origin"], "model")
            duplicate = post(chat["id"])
            self.assertEqual((duplicate["added"], duplicate["duplicates"]), (0, 1))
            server.store.approve_memory_suggestion(suggestion["id"])
            memory = server.store.list_memories()[0]
            self.assertEqual(memory["evidence_quote"], quote)
            self.assertEqual(memory["source_message_id"], message_id)
            off = server.store.add_persona("Off", "private", memory_mode="off")
            disabled_chat = server.store.create(model="mock:8b", persona_profile_id=off["id"])
            with self.assertRaises(HTTPError) as error:
                post(disabled_chat["id"])
            self.assertEqual(error.exception.code, 409)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
            self.temp.cleanup()


if __name__ == "__main__":
    unittest.main()