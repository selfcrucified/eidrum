import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from eidrum.agent_tools import execute_agent_tool
from eidrum.projects import PROJECT_CHARS, project_context, workspace_for_project
from eidrum.recall import keywords, select_facts
from eidrum.semantic import SemanticMemory
from eidrum.server import create_backup_bytes, restore_backup_bytes
from eidrum.storage import Store
from test_semantic import FakeEmbeddingProvider
import test_app


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "memory.sqlite")
        self.a = self.store.save_project("FLOW","Optimize hardware","Keep checkpoints")["id"]
        self.b = self.store.save_project("NOTES")["id"]

    def tearDown(self):
        self.temp.cleanup()

    def chat(self, project_id=None, **kw):
        return self.store.create(project_id=project_id, **kw)

    def test_chat_recall_search_move_and_archive(self):
        with self.assertRaises(ValueError):
            self.store.save_project("flow")
        a, b, general = [self.chat(p) for p in (self.a,self.b,None)]
        for c, value in [(a,"alpha"),(b,"beta"),(general,"global")]:
            self.store.append(c["id"],"user","маркер "+value)
        target = self.chat(self.a)
        self.assertEqual({r["chat_id"] for r in self.store.recall_messages(target,keywords("маркер"))},{a["id"]})
        self.assertEqual({r["chat_id"] for r in self.store.recall_messages(target,[],recent_fallback=True)},{a["id"]})
        self.assertEqual([r["id"] for r in self.store.search("маркер",project_id=self.b)],[b["id"]])
        self.assertEqual([r["id"] for r in self.store.search("маркер",project_id=None)],[general["id"]])
        self.store.move_chat_to_project(a["id"],self.b)
        self.assertEqual(self.store.recall_messages(target,keywords("маркер")),[])
        self.assertEqual({r["chat_id"] for r in self.store.recall_messages(self.chat(self.b),keywords("маркер"))},{a["id"],b["id"]})
        self.store.archive_project(self.b)
        with self.assertRaises(ValueError):
            self.chat(self.b)
        with self.assertRaises(ValueError):
            self.store.move_chat_to_project(target["id"],self.b)
        self.assertEqual(self.store.get(b["id"])["project_id"],self.b)
        self.store.archive_project(self.b,False)
        self.assertEqual(self.chat(self.b)["project_id"],self.b)

    def test_facts_versions_suggestions_and_persona(self):
        global_fact = self.store.add_memory("Глобальный компьютер",fact_key="компьютер")
        a = self.store.add_memory("FLOW компьютер",fact_key="компьютер",project_id=self.a)
        b = self.store.add_memory("NOTES компьютер",fact_key="компьютер",project_id=self.b)
        p = self.store.add_persona("NPC","private")
        private = self.store.add_memory("Личный факт",persona_id=p["id"],project_id=self.a)
        self.assertEqual({f["id"] for f in self.store.memories_for_chat(self.chat(self.a))},{global_fact["id"],a["id"]})
        self.assertEqual([f["id"] for f in self.store.memories_for_chat(self.chat())],[global_fact["id"]])
        self.assertEqual([f["id"] for f in self.store.memories_for_chat(self.chat(self.a,persona_profile_id=p["id"]))],[private["id"]])
        self.assertNotIn("Глобальный", "\n".join(select_facts(self.store.memories_for_chat(self.chat(self.a)),keywords("компьютер"))))
        suggestion = self.store.suggest_memory("Новый FLOW",fact_key="компьютер",project_id=self.a)
        self.store.update_memory(b["id"],content="Другой NOTES")
        self.assertEqual(self.store.list_memory_suggestions()[0]["stale"],0)
        self.assertEqual(self.store.approve_memory_suggestion(suggestion["id"])["id"],a["id"])
        self.assertEqual(self.store.memory_history(a["id"])["versions"][0]["content"],"FLOW компьютер")
        self.assertFalse(any("FLOW" in r["content"] for r in self.store.memory_timeline_for_chat(self.chat(self.b),[])))
        with self.assertRaises(ValueError):
            self.store.move_memory_to_project(a["id"],self.b)
        self.store.retire_memory(b["id"])
        self.store.move_memory_to_project(a["id"],self.b)
        self.assertEqual(self.store.memory_history(a["id"])["current"]["project_id"],self.b)
        self.assertEqual(self.store.memory_timeline_for_chat(self.chat(self.a),[]),[])
        # Reopening an existing DB must preserve the project-aware uniqueness index.
        self.store = Store(self.store.path)
        self.assertEqual(self.store.add_memory("Новый FLOW",fact_key="компьютер",project_id=self.a)["project_id"],self.a)

    def test_semantic_scopes_and_move(self):
        a,b,g = [self.chat(p) for p in (self.a,self.b,None)]
        ids = [self.store.append(c["id"],"user","Мой мотоцикл "+str(c["project_id"])) for c in (a,b,g)]
        facts = [self.store.add_memory("Кошка Снежинка "+str(p),project_id=p)["id"] for p in (self.a,self.b,None)]
        index=SemanticMemory(self.store,FakeEmbeddingProvider(),threading.Lock(),autostart=False)
        try:
            index.configure("mock-embedding:latest")
            with patch("eidrum.semantic.ram_pressure",return_value=False):
                while index.index_batch(): pass
                target=self.chat(self.a)
                self.assertEqual({r["id"] for r in index.search(target,"двухколёсный",None)[0]},{ids[0]})
                self.assertEqual(set(index.search(target,"хвостатая",None)[1]),{facts[0],facts[2]})
                self.store.move_chat_to_project(b["id"],self.a)
                self.assertEqual({r["id"] for r in index.search(target,"двухколёсный",None)[0]},{ids[0],ids[1]})
        finally:
            index.close()

    def test_project_task_context_tools_and_workspace_backup(self):
        chat=self.chat(self.a)
        private=self.store.add_persona("NPC","private")
        npc=self.chat(self.a,persona_profile_id=private["id"])
        def task(c,title):
            return execute_agent_tool("create_agent_task",{"title":title,"objective":"Goal","steps":["Next"]},self.root,store=self.store,chat=c)
        a=task(chat,"Visible task")
        b=task(self.chat(self.b),"Other task")
        hidden=task(npc,"Private task")
        self.assertEqual([x["id"] for x in self.store.list_agent_tasks(chat=chat)],[a["id"]])
        self.assertEqual([x["id"] for x in self.store.list_agent_tasks(chat=npc)],[hidden["id"]])
        self.assertIn("error",execute_agent_tool("update_agent_task",{"task_id":b["id"],"status":"completed"},self.root,store=self.store,chat=chat))
        self.assertIn("Visible task",project_context(self.store,chat))
        self.assertNotIn("Private task",project_context(self.store,chat))
        self.assertLessEqual(len(project_context(self.store,chat)),PROJECT_CHARS)
        self.assertNotIn("Visible task",project_context(self.store,chat,include_tasks=False))
        self.store.update_persona(private["id"],memory_mode="off")
        off=self.chat(self.a,persona_profile_id=private["id"])
        local=task(off,"Local only")
        self.assertEqual([x["id"] for x in self.store.list_agent_tasks(chat=off)],[local["id"]])
        self.assertEqual(self.store.list_agent_tasks(chat=self.chat(self.a,persona_profile_id=private["id"])),[])
        workspace=self.root/"agent_workspace"
        wa,wb=[workspace_for_project(workspace,p) for p in (self.a,self.b)]
        self.assertTrue(execute_agent_tool("create_workspace_file",{"filename":"work.md","content":"FLOW material"},self.root,wa)["created"])
        self.assertEqual(execute_agent_tool("list_workspace_files",{},self.root,wb)["files"],[])
        payload=create_backup_bytes(self.store)
        self.store.move_chat_to_project(chat["id"],self.b)
        (wa/"work.md").unlink()
        restore_backup_bytes(self.store,payload)
        self.assertEqual(self.store.get(chat["id"])["project_id"],self.a)
        self.assertEqual((wa/"work.md").read_text(),"FLOW material")
        self.assertEqual(self.store.get_agent_task(a["id"])["project_id"],self.a)


class ProjectAPITests(unittest.TestCase):
    # Reuse the test harness without inheriting the entire existing test suite.
    setUp = test_app.Tests.setUp
    tearDown = test_app.Tests.tearDown
    call = test_app.Tests.call

    def test_project_api_chat_prompt_and_moves(self):
        with self.assertRaises(HTTPError) as error:
            self.call("/api/projects",authorized=False)
        self.assertEqual(error.exception.code,403)
        a=self.call("/api/projects","POST",{"name":"FLOW","description":"Goal ALPHA","instructions":"Use checkpoints"})["id"]
        b=self.call("/api/projects","POST",{"name":"NOTES","description":"Goal BETA"})["id"]
        ca=self.call("/api/chats","POST",{"model":"mock:8b","project_id":a})["id"]
        cb=self.call("/api/chats","POST",{"model":"mock:8b","project_id":b})["id"]
        self.call("/api/memory","POST",{"content":"other-project secret","project_id":b})
        self.call("/api/agent/tasks","POST",{"title":"Continue FLOW","objective":"Goal","steps":["Next step"],"project_id":a})
        self.call("/api/chats/"+ca+"/send","POST",{"model":"mock:8b","message":"Запомни решение: backend = SQLite"},raw=True)
        system=self.provider.last_messages[0]["content"]
        self.assertIn("Goal ALPHA",system)
        self.assertIn("Continue FLOW",system)
        self.assertIn("backend",system)
        self.assertNotIn("Goal BETA",system)
        self.assertNotIn("other-project secret",system)
        facts=self.call("/api/memory")["memories"]
        fact=next(f for f in facts if f["fact_key"]=="backend")
        self.assertEqual(fact["category"],"Решения")
        self.assertEqual(fact["project_id"],a)
        self.assertEqual(len(self.call("/api/agent/tasks?project_id="+str(a))["tasks"]),1)
        self.assertEqual(self.call("/api/agent/tasks?project_id="+str(b))["tasks"],[])
        workspace = self.path.parent / "agent_workspace"
        wa = workspace_for_project(workspace,a)
        execute_agent_tool("create_workspace_file",{"filename":"plan.md","content":"project A only"},self.path.parent,wa)
        self.assertEqual(self.call("/api/workspace?project_id="+str(b))["files"],[])
        self.assertEqual(self.call("/api/workspace")["files"],[])
        self.assertEqual(self.call("/api/workspace/plan.md?project_id="+str(a))["content"],"project A only")
        with self.assertRaises(HTTPError) as e:
            self.call("/api/workspace/plan.md?project_id="+str(b))
        self.assertEqual(e.exception.code,404)
        with self.assertRaises(HTTPError) as e:
            self.call("/api/chats/"+ca+"/project","POST",{"project_id":b})
        self.assertEqual(e.exception.code,400)
        moved=self.call("/api/chats/"+ca+"/project","POST",{"confirm":True,"project_id":b})
        self.assertEqual(moved["project_id"],b)
        self.assertEqual(self.call("/api/projects/"+str(a))["id"],a)
        self.assertEqual(self.call("/api/memory/"+str(fact["id"])+"/history")["current"]["project_id"],a)
        self.call("/api/projects/"+str(b)+"/archive","POST",{"confirm":True})
        with self.assertRaises(HTTPError) as e:
            self.call("/api/chats","POST",{"model":"mock:8b","project_id":b})
        self.assertEqual(e.exception.code,400)
        self.assertEqual(self.call("/api/chats/"+cb)["project_id"],b)
