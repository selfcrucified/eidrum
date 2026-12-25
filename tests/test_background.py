"""Regression tests: optional maintenance must yield to conversations."""
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from eidrum.background import BackgroundDeferred, IdlePolicy, memory_pressure
from eidrum.provider import ModelProvider, OllamaProvider
from eidrum.agent_runner import AgentTaskRunner
from eidrum.server import Server
from eidrum.storage import Store
from eidrum.knowledge import KnowledgeGraph, migrate_knowledge_schema
from eidrum.curator import MemoryCurator, migrate_curator_schema
from test_knowledge import GraphProvider
from test_curator import CuratorProvider
from test_semantic import FakeEmbeddingProvider
from eidrum.semantic import SemanticMemory


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        self.active = set()
        self.now = 10
        self.busy = False
        self.pressure = False
        self.policy = IdlePolicy(self.active, lambda: self.busy, quiet_seconds=5,
                                 clock=lambda: self.now, pressure=lambda: self.pressure)

    def test_idle_grace_agent_and_pressure(self):
        self.assertFalse(self.policy.ready())
        self.now += 5
        self.assertTrue(self.policy.ready())
        self.active.add("chat")
        self.assertFalse(self.policy.ready())
        self.active.clear()
        self.policy.note_foreground()
        self.now += 4
        self.assertFalse(self.policy.ready())
        self.now += 1
        self.busy = True
        self.assertFalse(self.policy.ready())
        self.busy = False
        self.pressure = True
        self.assertFalse(self.policy.ready())
        self.now += 1
        self.pressure = False
        self.assertTrue(self.policy.ready())

    def test_residency_and_cancellation(self):
        self.now += 5
        active = self.active
        class Provider(ModelProvider):
            resident = None
            calls = 0
            closed = False
            def loaded_models(self): return self.resident
            def embedding_models(self): return ["embed"]
            def stream_background(self, model, messages, budget):
                self.calls += 1
                try:
                    yield {"message":{"content":"partial"},"done":False}
                    active.add("chat")
                    yield {"message":{"content":"remainder"},"done":True}
                finally:
                    self.closed = True
        provider = Provider()
        for resident in (None, {"other"}, {"unknown", "embed"}):
            provider.resident = resident
            with self.assertRaises(BackgroundDeferred):
                list(self.policy.stream(provider, "model", [], budget=64))
        self.assertEqual(provider.calls, 0)
        for resident in (set(), {"embed"}, {"model"}):
            provider.resident = resident
            provider.closed = False
            self.active.clear()
            with self.assertRaises(BackgroundDeferred):
                list(self.policy.stream(provider, "model", [], budget=64))
            self.assertTrue(provider.closed)
        self.assertEqual(provider.calls, 3)

    def test_incomplete_stream_is_retryable(self):
        self.now += 5
        class Provider(ModelProvider):
            def loaded_models(self): return set()
            def stream_background(self, model, messages, budget):
                yield {"message":{"content":"partial"},"done":False}
        with self.assertRaises(BackgroundDeferred):
            list(self.policy.stream(Provider(), "model", [], budget=64))
        class Length(Provider):
            def stream_background(self, model, messages, budget):
                yield {"done":True,"done_reason":"length"}
        with self.assertRaises(BackgroundDeferred):
            list(self.policy.stream(Length(), "model", [], budget=64))

    def test_graph_keeps_pending_after_preemption(self):
        self.now += 5
        active = self.active
        class Provider(GraphProvider):
            interrupted = True
            def loaded_models(self): return {"mock:8b"}
            def stream_background(self, model, messages, budget):
                if self.interrupted:
                    active.add("chat")
                yield from self.stream(model, messages)
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp)/"memory.sqlite")
            with store.connect() as db: migrate_knowledge_schema(db)
            provider = Provider()
            graph = KnowledgeGraph(store, provider, threading.Lock(), active,
                                   autostart=False, policy=self.policy)
            try:
                store.add_memory("Alice uses EIDRUM for local work.")
                with self.assertRaises(BackgroundDeferred):
                    graph.process_one(background=True)
                self.assertEqual(graph.status()["pending"], 1)
                self.assertEqual(graph.status()["relations"], 0)
                active.clear()
                provider.interrupted = False
                self.assertTrue(graph.process_one(background=True))
                self.assertEqual(graph.status()["pending"], 0)
                self.assertEqual(graph.status()["relations"], 1)
            finally: graph.close()

    def test_curator_keeps_cursor_after_preemption(self):
        self.now += 5
        active = self.active
        class Provider(CuratorProvider):
            interrupted = True
            def loaded_models(self): return {"mock:8b"}
            def stream_background(self, model, messages, budget):
                if self.interrupted:
                    active.add("chat")
                yield from self.stream(model, messages)
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp)/"memory.sqlite")
            with store.connect() as db: migrate_curator_schema(db)
            chat = store.create(model="mock:8b")
            store.append(chat["id"], "user", "I prefer concise, direct answers.")
            provider = Provider()
            worker = MemoryCurator(store, provider, threading.Lock(), active,
                                   autostart=False, policy=self.policy)
            try:
                with self.assertRaises(BackgroundDeferred):
                    worker.process_one(background=True)
                self.assertEqual(worker.status()["pending_chats"], 1)
                self.assertEqual(store.list_memory_suggestions(), [])
                active.clear()
                provider.interrupted = False
                self.assertTrue(worker.process_one(background=True))
                self.assertEqual(worker.status()["pending_chats"], 0)
                self.assertEqual(len(store.list_memory_suggestions()), 1)
            finally: worker.close()

    def test_embedding_batch_yields_and_resumes(self):
        self.now += 5
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp)/"memory.sqlite")
            provider = FakeEmbeddingProvider()
            index = SemanticMemory(store, provider, threading.Lock(),
                                   autostart=False, policy=self.policy)
            try:
                index.configure("mock-embedding:latest")
                chat = store.create()
                for n in range(7):
                    store.append(chat["id"],"user",f"Memory item {n}")
                self.active.add("chat")
                with self.assertRaises(BackgroundDeferred):
                    index.index_batch(background=True)
                self.assertEqual(provider.calls, [])
                self.active.clear()
                while index.index_batch(background=True): pass
                self.assertEqual([len(c) for c in provider.calls], [3,3,1])
                self.assertEqual(index.status()["indexed"], 7)
            finally: index.close()

    def test_agent_pressure_is_injected(self):
        with patch("eidrum.background.read_memory", return_value=SimpleNamespace(percent=85,available=4*1024**3)):
            self.assertTrue(memory_pressure(85,2048))
            self.assertFalse(memory_pressure())
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            runner = AgentTaskRunner(Store(root/"memory.sqlite"), ModelProvider(),
                                     root, root/"agents", threading.Lock(),
                                     memory_probe=lambda: SimpleNamespace(percent=40,available=6*1024**3))
            self.assertIsNone(runner._should_pause())
            runner.memory_probe = lambda: SimpleNamespace(percent=92,available=6*1024**3)
            self.assertIn("92%", runner._should_pause())
            runner.memory_probe = lambda: SimpleNamespace(percent=40,available=1024**3)
            self.assertIn("RAM", runner._should_pause())

    def test_mock_server_never_starts_inference_workers(self):
        with tempfile.TemporaryDirectory() as temp:
            server = Server(Path(temp)/"memory.sqlite", GraphProvider())
            try:
                self.assertIsNone(server.knowledge.thread)
                self.assertIsNone(server.curator.worker)
                self.assertIsNone(server.semantic.worker)
            finally: server.server_close()

    def test_ollama_background_budget_and_ttl(self):
        provider = OllamaProvider(keep_alive="10m")
        provider._chat_stream = lambda payload: payload
        background = provider.stream_background("model", [], 1024)
        self.assertEqual(background["keep_alive"],"60s")
        self.assertEqual(background["options"]["num_predict"],1024)
        self.assertFalse(background["think"])
        self.assertEqual(provider.stream("model", [])["keep_alive"],"10m")
        with self.assertRaises(ValueError):
            provider.stream_background("model", [], 2049)
