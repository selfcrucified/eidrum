import json
import tempfile
import threading
import unittest
from pathlib import Path

from eidrum.knowledge import KnowledgeGraph, extract, migrate_knowledge_schema
from eidrum.provider import ModelProvider
from eidrum.storage import Store


class GraphProvider(ModelProvider):
    def __init__(self): self.calls=[]
    def models(self): return ["mock:8b"]
    def stream(self, model, messages, tools=None):
        self.calls.append((model,messages))
        content=messages[-1]["content"]
        subject="Alice" if "Alice" in content else "Bob"
        obj="EIDRUM" if "EIDRUM" in content else "HEXAI"
        evidence=content[:min(40,len(content))]
        payload={"relations":[{"subject":subject,"subject_type":"person","predicate":"uses","object":obj,"object_type":"project","evidence":evidence,"confidence":0.95}]}
        yield {"message":{"content":json.dumps(payload)},"done":True}


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.temp.name)/"memory.sqlite")
        with self.store.connect() as db: migrate_knowledge_schema(db)
        self.provider=GraphProvider()
        self.graph=KnowledgeGraph(self.store,self.provider,threading.Lock(),autostart=False)
        self.alice=self.store.add_persona("Alice NPC","private persona",memory_mode="personal")
        self.bob=self.store.add_persona("Bob NPC","private persona",memory_mode="personal")
        self.chat_a=self.store.create(model="mock:8b",persona_profile_id=self.alice["id"])
        self.chat_b=self.store.create(model="mock:8b",persona_profile_id=self.bob["id"])
    def tearDown(self):
        self.graph.close(); self.temp.cleanup()
    def test_graph_is_evidence_grounded_and_persona_isolated(self):
        a=self.store.add_memory("Alice uses EIDRUM for local work.",persona_id=self.alice["id"],persona_name="Alice NPC")
        b=self.store.add_memory("Bob uses HEXAI for private work.",persona_id=self.bob["id"],persona_name="Bob NPC")
        self.assertTrue(self.graph.process_one())
        self.assertTrue(self.graph.process_one())
        alice=self.graph.search(self.chat_a,["Alice","EIDRUM"])
        bob=self.graph.search(self.chat_b,["Bob","HEXAI"])
        self.assertEqual(len(alice),1); self.assertEqual(alice[0]["subject"],"Alice")
        self.assertEqual(len(bob),1); self.assertEqual(bob[0]["subject"],"Bob")
        self.assertEqual(self.graph.search(self.chat_a,["Bob","HEXAI"]),[])
        self.assertEqual(self.graph.search(self.chat_b,["Alice","EIDRUM"]),[])
        self.assertEqual(self.graph.status()["relations"],2)
    def test_updated_fact_replaces_old_relations_and_retired_fact_is_hidden(self):
        memory=self.store.add_memory("Alice uses EIDRUM for local work.",persona_id=self.alice["id"],persona_name="Alice NPC")
        mid=memory["id"]
        self.graph.process_one()
        self.assertEqual(len(self.graph.search(self.chat_a,["Alice"])),1)
        self.store.update_memory(mid,content="Alice uses HEXAI for private work.")
        self.assertTrue(self.graph.process_one())
        self.assertEqual(self.graph.search(self.chat_a,["EIDRUM"]),[])
        self.assertEqual(len(self.graph.search(self.chat_a,["HEXAI"])),1)
        self.store.retire_memory(mid)
        self.assertEqual(self.graph.search(self.chat_a,["Alice"]),[])
        self.assertEqual(self.graph.status()["relations"],0)
    def test_server_exposes_graph_index_status(self):
        server=__import__("eidrum.server",fromlist=["Server"]).Server(Path(self.temp.name)/"server.sqlite",self.provider)
        thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        try:
            from urllib.request import Request, urlopen
            request=Request(server.url+"/api/memory",headers={"X-Eidrum-Token":server.token})
            with urlopen(request,timeout=5) as response: payload=json.loads(response.read().decode("utf-8"))
            self.assertEqual(set(payload["knowledge"]),{"entities","relations","pending","error"})
            self.assertEqual(payload["knowledge"]["pending"],0)
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=3)

    def test_parser_handles_code_fences_alternate_keys_and_trailing_text(self):
        class AlternateProvider(GraphProvider):
            def stream(self,model,messages,tools=None):
                raw="""```json
{"relations":[{"subject":"EIDRUM","type":"has","object":"local AI assistant"}]}
```
Additional note: extraction complete.
"""
                yield {"message":{"content":raw},"done":True}
        result=extract(AlternateProvider(),"mock:8b","EIDRUM is a local AI assistant.")
        self.assertEqual(len(result),1)
        self.assertEqual(result[0][2],"is a")
        self.assertEqual(result[0][5],"EIDRUM is a local AI assistant.")
        self.assertEqual(result[0][6],0.85)

    def test_parser_resolves_explicit_pronoun_from_previous_sentence(self):
        class PronounProvider(GraphProvider):
            def stream(self,model,messages,tools=None):
                raw={"relations":[{"subject":"EIDRUM","predicate":"stores","object":"approved memories"}]}
                yield {"message":{"content":json.dumps(raw)},"done":True}
        source="EIDRUM is a local AI assistant. It stores approved memories in SQLite."
        result=extract(PronounProvider(),"mock:8b",source)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0][2],"stores")
        self.assertEqual(result[0][5],source)

    def test_invalid_or_unsubstantiated_evidence_is_rejected(self):
        class BadProvider(GraphProvider):
            def stream(self,model,messages,tools=None):
                yield {"message":{"content":json.dumps({"relations":[{"subject":"Alice","predicate":"knows","object":"EIDRUM","evidence":"not in source","confidence":0.99}]})},"done":True}
        self.assertEqual(extract(BadProvider(),"mock:8b","Alice works locally."),[])


if __name__ == "__main__": unittest.main()