import io
import json
import sqlite3
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from eidrum.provider import ModelProvider, OllamaProvider
from eidrum.recall import keywords, select_facts
from eidrum.semantic import SemanticMemory, CHUNK_SIZE, hybrid_records, pack_vector, embedding_input, VERSION
from eidrum.server import create_backup_bytes, restore_backup_bytes
from eidrum.storage import Store


class FakeEmbeddingProvider(ModelProvider):
    """Deterministic surrogate vectors. Tests wiring, not real model quality."""
    def __init__(self):
        self.digest = "test-digest-v1"
        self.calls = []
        self.failure = False

    def embedding_models(self):
        return ["mock-embedding:latest"]

    def embedding_identity(self, model):
        if model not in self.embedding_models():
            raise ValueError("not installed")
        return self.digest

    def embed(self, model, texts):
        self.calls.append(list(texts))
        if self.failure:
            raise OSError("offline")
        result = []
        for text in texts:
            low = text.casefold()
            vehicle = any(w in low for w in ("мотоцикл", "двухколёсный", "bajaj", "пульсар"))
            pet = any(w in low for w in ("снежинка", "питомец", "кошка", "хвостатая"))
            if vehicle or pet:
                result.append([float(vehicle),float(pet),0.,0.])
            elif "маркерхвоста" in low or "далёкий эпизод" in low:
                result.append([0., 0., 1., 0.])
            else:
                result.append([0., 0., 0., 1.])
        return result


class SemanticTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "memory.sqlite"
        self.store = Store(self.path)
        self.provider = FakeEmbeddingProvider()
        self.lock = threading.Lock()
        from eidrum.background import IdlePolicy
        self.index = SemanticMemory(self.store,self.provider,self.lock,autostart=False,
                                   policy=IdlePolicy(set(), quiet_seconds=0, pressure=lambda: False))
        self.index.configure("mock-embedding:latest")
        self.ram = patch("eidrum.semantic.ram_pressure", return_value=False)
        self.ram.start()

    def tearDown(self):
        self.ram.stop()
        self.index.close()
        self.temp.cleanup()

    def finish_index(self):
        for _ in range(100):
            if not self.index.index_batch():
                break
        else:
            self.fail("index failed to converge")

    def test_paraphrase_and_fact_retrieval_with_scope(self):
        shared = self.store.create()
        mid = self.store.append(shared["id"], "user", "Мой мотоцикл Bajaj Pulsar NS200.")
        self.store.append(shared["id"], "assistant", "Уже обсуждали обслуживание.")
        fact = self.store.add_memory("Кошка Снежинка", "Личное")
        profile = self.store.add_persona("NPC","инструкции")
        private = self.store.create(persona_profile_id=profile["id"])
        secret = self.store.append(private["id"], "user", "Секретный мотоцикл PRIVATE")
        pf = self.store.add_memory("Кошка SECRET", persona_id=profile["id"])
        self.finish_index()
        current = self.store.create()
        self.assertEqual(self.store.recall_messages(current,keywords("двухколёсный")), [])
        result, facts = self.index.search(current,"двухколёсный",None)
        self.assertIn(mid, [r["id"] for r in result])
        self.assertGreaterEqual(next(r for r in result if r["id"] == mid)["semantic_score"], .55)
        self.assertNotIn("semantic_score", next(r for r in result if "обслуживание" in r["content"]))
        self.assertNotIn(secret, [r["id"] for r in result])
        self.assertTrue(any("обслуживание" in r["content"] for r in result))
        _, facts = self.index.search(current,"хвостатая",None)
        self.assertIn(fact["id"],facts)
        self.assertNotIn(pf["id"],facts)
        self.assertIn("Снежинка",select_facts(self.store.memories_for_chat(current), [], semantic_scores=facts)[0])
        private_target = self.store.create(persona_profile_id=profile["id"])
        records, _ = self.index.search(private_target, "двухколёсный", None)
        self.assertEqual([r["id"] for r in records], [secret])
        self.store.update_persona(profile["id"],memory_mode="mixed")
        mixed = self.store.create(persona_profile_id=profile["id"])
        records, _ = self.index.search(mixed, "двухколёсный", None)
        self.assertTrue({secret,mid}.issubset({r["id"] for r in records}))
        self.store.update_persona(profile["id"],memory_mode="off")
        off = self.store.create(persona_profile_id=profile["id"])
        self.assertEqual(self.index.search(off, "двухколёсный", None),([],{}))

    def test_full_chunk_coverage_and_restart(self):
        source = self.store.create()
        payload = "Первая часть рассказа. " * 90 + "\nМАРКЕРХВОСТА: важная деталь."
        mid = self.store.append(source["id"],"user",payload)
        self.index.index_batch()
        self.assertLess(self.index.status()["indexed"], self.index.status()["total"])
        self.index.close()
        from eidrum.background import IdlePolicy
        self.index = SemanticMemory(self.store,self.provider,self.lock,autostart=False,
                                   policy=IdlePolicy(set(), quiet_seconds=0, pressure=lambda: False))
        self.finish_index()
        self.assertEqual(self.index.status()["indexed"],1)
        self.assertGreater(self.index.status()["chunks"],2)
        records, _ = self.index.search(self.store.create(),"далёкий эпизод",None)
        self.assertEqual(records[0]["id"],mid)
        self.assertIn("МАРКЕРХВОСТА",records[0]["content"])
        self.assertEqual(self.store.get(source["id"])["messages"][0]["content"],payload)
        self.assertTrue(all(len(text)<=CHUNK_SIZE for batch in self.provider.calls[:-1] for text in batch))

    def test_compact_fact_metadata_and_project_scope(self):
        project = self.store.save_project("Испытания")
        other = self.store.save_project("Изолированный")
        fact = self.store.add_memory("PILOT-NEW", "Транспорт", fact_key="мотоцикл", project_id=project["id"])
        private = self.store.add_memory("PILOT-SECRET", "Транспорт", fact_key="мотоцикл", project_id=other["id"])
        self.finish_index()
        chat = self.store.create(project_id=project["id"])
        _, scores = self.index.search(chat, "двухколёсный", None)
        self.assertIn(fact["id"], scores)
        self.assertNotIn(private["id"], scores)
        self.assertIn("PILOT-NEW", select_facts(self.store.memories_for_chat(chat), [], semantic_scores=scores)[0])
        self.assertEqual(self.store.memory_history(fact["id"])["current"]["content"], "PILOT-NEW")

    def test_metadata_only_update_invalidates_and_reindexes_every_chunk(self):
        fact = self.store.add_memory("A" * 1400, fact_key="мотоцикл")
        self.finish_index()
        self.assertTrue(all("мотоцикл: " in text and len(text) <= CHUNK_SIZE
                            for batch in self.provider.calls for text in batch))
        with self.store.connect() as db:
            # Direct metadata-only update, independently of the content trigger.
            db.execute("UPDATE memories SET fact_key='',category='Кошка' WHERE id=?", (fact["id"],))
        chat = self.store.create()
        self.assertNotIn(fact["id"], self.index.search(chat, "двухколёсный", None)[1])
        self.finish_index()
        self.assertNotIn(fact["id"], self.index.search(chat, "двухколёсный", None)[1])
        self.assertIn(fact["id"], self.index.search(chat, "хвостатая", None)[1])
        with self.store.connect() as db:
            offsets = db.execute("SELECT offset,size FROM semantic_chunks WHERE kind='fact' AND source_id=? ORDER BY offset",
                                 (fact["id"],)).fetchall()
        self.assertGreater(len(offsets), 2)
        self.assertEqual(offsets[-1]["offset"] + offsets[-1]["size"], 1400)
        self.assertTrue(all(b["offset"] < a["offset"] + a["size"] for a, b in zip(offsets, offsets[1:])))

    def test_metadata_edit_during_embedding_cannot_commit_stale_vector(self):
        fact = self.store.add_memory("A-1", fact_key="мотоцикл")
        embed = self.provider.embed
        def edit_during_embed(model, texts):
            vectors = embed(model, texts)
            self.store.update_memory(fact["id"], fact_key="кошка")
            return vectors
        with patch.object(self.provider, "embed", side_effect=edit_during_embed):
            self.assertEqual(self.index.index_batch(), 0)
        self.assertEqual(self.index.status()["chunks"], 0)
        self.finish_index()
        chat = self.store.create()
        self.assertNotIn(fact["id"], self.index.search(chat, "двухколёсный", None)[1])
        self.assertIn(fact["id"], self.index.search(chat, "хвостатая", None)[1])

    def test_direct_hits_cannot_be_crowded_out_by_neighbors(self):
        ids = []
        for i in range(5):
            source = self.store.create()
            ids.append(self.store.append(source["id"], "user", f"Мотоцикл {i}"))
            self.store.append(source["id"], "assistant", f"Уточнение {i}")
        self.finish_index()
        target = self.store.create()
        records, _ = self.index.search(target, "двухколёсный", None, limit=5)
        self.assertEqual([r["id"] for r in records[:4]], list(reversed(ids))[:4])
        self.assertEqual(len(records), 5)
        self.assertTrue(all("semantic_score" in r for r in records[:4]))
        self.assertNotIn("semantic_score", records[-1])
        self.assertEqual(records[-1]["content"], "Уточнение 4")
        records, _ = self.index.search(target, "двухколёсный", None, limit=2)
        self.assertEqual([r["id"] for r in records], list(reversed(ids))[:2])

    def test_update_delete_digest_change_and_model_failure(self):
        source = self.store.create()
        self.store.append(source["id"],"user","У меня мотоцикл Bajaj")
        fact = self.store.add_memory("Кошка Снежинка")
        self.finish_index()
        current = self.store.create()
        self.store.update_memory(fact["id"],content="Новый текст")
        _, ranks = self.index.search(current,"питомец",None)
        self.assertNotIn(fact["id"],ranks)
        self.store.delete(source["id"])
        self.assertEqual(self.index.search(current,"двухколёсный",None)[0],[])
        self.finish_index()
        self.provider.digest = "test-digest-v2"
        self.assertEqual(self.index.search(current,"Новый текст",None),([],{}))
        self.assertEqual(self.index.status()["chunks"],0)
        self.finish_index()
        self.provider.failure = True
        self.assertEqual(self.index.search(current,"Новый текст",None),([],{}))
        self.assertIn("текстовый",self.index.status()["error"])

    def test_backup_omits_derived_vectors_only(self):
        source = self.store.create()
        self.store.append(source["id"],"user","Мой мотоцикл Bajaj")
        self.finish_index()
        archive = create_backup_bytes(self.store)
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            snapshot = sqlite3.connect(":memory:")
            snapshot.deserialize(z.read("database.sqlite3"))
            self.assertEqual(snapshot.execute("SELECT count(*) FROM semantic_chunks").fetchone()[0],0)
            self.assertEqual(snapshot.execute("SELECT count(*) FROM messages").fetchone()[0],1)
            self.assertEqual(snapshot.execute("SELECT model FROM semantic_settings").fetchone()[0],"mock-embedding:latest")
            snapshot.close()
        self.assertGreater(self.index.status()["chunks"],0)
        restore_backup_bytes(self.store,archive)
        self.assertEqual(self.index.status()["chunks"],0)
        self.finish_index()
        self.assertEqual(self.index.status()["indexed"],1)

    def test_worker_respects_inference_lock(self):
        source = self.store.create()
        self.store.append(source["id"],"user","Мотоцикл Bajaj")
        self.lock.acquire()
        try:
            self.index.start()
            time.sleep(.15)
            self.assertEqual(self.provider.calls,[])
        finally:
            self.lock.release()
        self.index.wake_event.set()
        deadline = time.monotonic()+3
        while self.index.status()["indexed"]==0 and time.monotonic()<deadline:
            time.sleep(.02)
        self.assertEqual(self.index.status()["indexed"],1)

    def test_model_specific_asymmetric_embedding_prompts(self):
        self.assertEqual(embedding_input("embeddinggemma:latest", "text", "query"),
                         "task: search result | query: text")
        self.assertEqual(embedding_input("embeddinggemma:latest", "text", "document"),
                         "title: none | text: text")
        self.assertEqual(embedding_input("nomic-embed-text:latest", "text", "query"),
                         "search_query: text")
        self.assertEqual(embedding_input("nomic-embed-text:latest", "text", "document"),
                         "search_document: text")
        self.assertEqual(embedding_input("multilingual-e5-large", "text", "query"), "query: text")
        self.assertEqual(embedding_input("multilingual-e5-large", "text", "document"), "passage: text")
        self.assertTrue(embedding_input("qwen3-embedding:0.6b", "question", "query").startswith("Instruct: "))
        self.assertEqual(embedding_input("qwen3-embedding:0.6b", "passage", "document"), "passage")
        self.assertEqual(embedding_input("mock-embedding:latest", "text", "query"), "text")
        self.assertEqual(embedding_input("mock-embedding:latest", "text", "document"), "text")
        self.assertIn("v3", VERSION)
        with self.assertRaises(ValueError):
            embedding_input("embeddinggemma:latest", "text", "other")

    def test_embeddinggemma_prefixes_reach_indexer_and_query(self):
        provider = FakeEmbeddingProvider()
        provider.embedding_models = lambda: ["embeddinggemma:latest"]
        provider.embedding_identity = lambda model: "embeddinggemma-test-digest"
        source = self.store.create()
        self.store.append(source["id"], "user", "memory fixture")
        index = SemanticMemory(self.store, provider, self.lock, autostart=False)
        try:
            index.configure("embeddinggemma:latest")
            index.index_batch()
            self.assertTrue(provider.calls)
            self.assertEqual(provider.calls[0][0], "title: none | text: memory fixture")
            with patch("eidrum.semantic.ram_pressure", return_value=False):
                index.search(self.store.create(), "find this memory", None)
            self.assertEqual(provider.calls[-1][0], "task: search result | query: find this memory")
        finally:
            index.close()

    def test_validation_and_hybrid_ranking(self):
        for bad in ([float("nan")], [0], [True], [], ["1"]):
            with self.assertRaises(ValueError):
                pack_vector(bad)
        self.assertEqual(hybrid_records([{"id":1},{"id":2}],[{"id":3},{"id":2}],4)[0]["id"],2)
        lexical = {"id": 2, "content": "full lexical source"}
        merged = hybrid_records([lexical], [{"id": 2, "content": "semantic snippet", "semantic_score": .9}], 1)
        self.assertEqual(merged, [{"id": 2, "content": "full lexical source", "semantic_score": .9}])
        self.assertNotIn("semantic_score", lexical)


class AdapterTests(unittest.TestCase):
    def test_local_embedding_adapter(self):
        provider = OllamaProvider()
        tags = {"models":[{"name":"mock-embedding:latest","digest":"abc"},
                          {"name":"qwen3:8b","digest":"def"},
                          {"name":"embed:cloud","digest":"ghi"},
                          {"name":"remote-embed","digest":"z","remote_model":"cloud"}]}
        calls = []
        def fake_open(path,payload=None,timeout=300):
            calls.append((path,payload,timeout))
            answer = tags if path=="/api/tags" else {"embeddings":[[1.,0.],[0.,1.]]}
            return io.BytesIO(json.dumps(answer).encode())
        provider._open = fake_open
        self.assertEqual(provider.embedding_models(),["mock-embedding:latest"])
        self.assertEqual(provider.models(),["qwen3:8b"])
        self.assertEqual(provider.embedding_identity("mock-embedding:latest"),"abc")
        self.assertEqual(provider.embed("mock-embedding:latest",["a","b"]),[[1.,0.],[0.,1.]])
        path,payload,timeout = calls[-1]
        self.assertEqual(path,"/api/embed")
        self.assertEqual(payload["options"]["num_gpu"],0)
        self.assertEqual(payload["keep_alive"],"30s")
        self.assertEqual(payload["input"],["a","b"])
        self.assertLess(timeout,20)
        with self.assertRaises(ValueError):
            provider.embed("embed:cloud",["secret"])
