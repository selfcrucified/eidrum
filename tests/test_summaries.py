import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError

from eidrum.agent_tools import execute_agent_tool
from eidrum.recall import keywords
from eidrum.server import create_backup_bytes, restore_backup_bytes
from eidrum.storage import Store
from eidrum.summaries import (
    BLOCK_SIZE, ENTRY_CHARS, NODE_ENTRIES, SUMMARY_CHARS, SummaryWorker,
    advance_summary, configure_summaries, list_summaries, recall_summaries,
    summary_lines, summary_status,
)
import test_app


def fill(store, chat, n, marker):
    return [store.append(chat["id"], "user" if i % 2 == 0 else "assistant",
                         f"Решение {marker}: этап {i} проверен. Далее нужно проверить модуль {marker}-{i}.")
            for i in range(n)]


def drain(store):
    while advance_summary(store):
        pass


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "memory.sqlite")

    def tearDown(self):
        self.temp.cleanup()

    def test_hierarchy_incremental_reopen_and_budgets(self):
        c = self.store.create()
        ids = fill(self.store, c, 261, "alpha")
        drain(self.store)
        status = summary_status(self.store)
        self.assertEqual((status["blocks"],status["rollups"],status["covered"],status["max_level"]), (16,5,256,2))
        roots = list_summaries(self.store)["summaries"]
        self.assertEqual([n["message_count"] for n in roots],[256])
        original = self.store.get(c["id"])["messages"]
        for node in list_summaries(self.store,roots=False)["summaries"]:
            self.assertLessEqual(len(node["entries"]),NODE_ENTRIES)
            for entry in node["entries"]:
                self.assertIn(entry["message_id"],ids)
                self.assertLessEqual(len(entry["text"]),ENTRY_CHARS)
                message=next(m for m in original if m["id"]==entry["message_id"])
                self.assertIn(entry["text"],message["content"])
        self.store = Store(self.store.path)
        self.assertEqual(list_summaries(self.store)["summaries"],roots)
        self.assertFalse(advance_summary(self.store))
        fill(self.store,c,11,"beta")
        drain(self.store)
        self.assertEqual(summary_status(self.store)["covered"],272)
        records=self.store.recall_messages(c,keywords("alpha"),before_id=ids[-1])
        nodes=recall_summaries(self.store,c,ids[-1],records)
        lines,sources=summary_lines(nodes,keywords("alpha"),raw_ids=[r["id"] for r in records])
        self.assertTrue(lines)
        self.assertLessEqual(sum(len(x)+1 for x in lines),SUMMARY_CHARS)
        self.assertEqual(len(lines),len(sources))
        self.assertEqual(len({s["message_id"] for s in sources}),len(sources))
        self.assertFalse({s["message_id"] for s in sources}&{r["id"] for r in records})
        self.assertEqual(len(self.store.get(c["id"])["messages"]),272)

    def test_scopes_moves_disabled_and_adoption(self):
        pa=self.store.save_project("A")["id"]
        pb=self.store.save_project("B")["id"]
        npc=self.store.add_persona("Private","private")
        off=self.store.add_persona("Off","off",memory_mode="off")
        shared=self.store.create(project_id=pa)
        private=self.store.create(project_id=pa,persona_profile_id=npc["id"])
        disabled=self.store.create(project_id=pa,persona_profile_id=off["id"])
        other=self.store.create(project_id=pb)
        legacy=self.store.create(project_id=pa)
        for c,marker in ((shared,"SHARED"),(private,"PRIVATE"),(disabled,"OFF"),(other,"OTHER"),(legacy,"LEGACY")):
            fill(self.store,c,16,"маркер "+marker)
        with self.store.connect() as db:
            db.execute("UPDATE messages SET recall_scope=NULL WHERE chat_id=?",(legacy["id"],))
        drain(self.store)
        def retrieved(c,q="маркер",before=None):
            raw=self.store.recall_messages(c,keywords(q),before_id=before)
            return recall_summaries(self.store,c,before,raw)
        t=self.store.create(project_id=pa)
        self.assertEqual({n["chat_id"] for n in retrieved(t)},{shared["id"]})
        self.assertEqual({n["chat_id"] for n in retrieved(self.store.create(project_id=pa,persona_profile_id=npc["id"]))},{private["id"]})
        self.assertEqual(retrieved(self.store.create(project_id=pa,persona_profile_id=off["id"])),[])
        self.assertTrue(retrieved(disabled,before=10**9))
        # Defensive scope checks even if a caller supplies unauthorized raw hits.
        raw=[{"id":m["id"],"chat_id":private["id"]} for m in self.store.get(private["id"])["messages"]]
        self.assertEqual(recall_summaries(self.store,t,None,raw),[])
        self.store.move_chat_to_project(shared["id"],pb)
        self.assertEqual(retrieved(t),[])
        self.assertEqual(self.store.adopt_legacy_recall(legacy["id"]),16)
        self.assertEqual(retrieved(t),[])
        drain(self.store)
        self.assertEqual({n["chat_id"] for n in retrieved(t)},{legacy["id"]})
        self.assertEqual({n["chat_id"] for n in list_summaries(self.store,project_filter=pb,filter_project=True)["summaries"]},{shared["id"],other["id"]})

    def test_source_scopes_in_one_chat_never_mix(self):
        c=self.store.create()
        ids=fill(self.store,c,8,"PUBLIC")
        npc=self.store.add_persona("NPC","private")
        self.store.update(c["id"],persona_profile_id=npc["id"])
        ids+=fill(self.store,c,8,"SECRET")
        drain(self.store)
        nodes=list_summaries(self.store,roots=False)["summaries"]
        self.assertGreaterEqual(len(nodes),2)
        with self.store.connect() as db:
            for n in nodes:
                for e in n["entries"]:
                    self.assertEqual(db.execute("SELECT recall_scope FROM messages WHERE id=?",(e["message_id"],)).fetchone()[0],n["scope"])
        t=self.store.create()
        raw=self.store.recall_messages(t,keywords("PUBLIC SECRET"))
        self.assertTrue(raw)
        for n in recall_summaries(self.store,t,None,raw):
            self.assertEqual(n["scope"],0)
            self.assertFalse(any("SECRET" in e["text"] for e in n["entries"]))

    def test_invalidation_rebuild_and_backup(self):
        c=self.store.create()
        ids=fill(self.store,c,32,"ORIGINAL")
        drain(self.store)
        self.assertEqual(summary_status(self.store)["blocks"],2)
        self.assertTrue(list_summaries(self.store,query="original")["summaries"])
        with self.store.connect() as db:
            db.execute("UPDATE messages SET content='Решение изменено: NEWMARKER' WHERE id=?",(ids[0],))
            db.execute("DELETE FROM messages WHERE id=?",(ids[1],))
        self.assertEqual(list_summaries(self.store)["summaries"],[])
        drain(self.store)
        self.assertEqual(summary_status(self.store)["covered"],16)
        self.assertTrue(list_summaries(self.store,query="newmarker")["summaries"])
        configure_summaries(self.store,enabled=False)
        self.assertFalse(advance_summary(self.store))
        self.assertEqual(recall_summaries(self.store,c,10**9,[]),[])
        sources=[{"chat_id":c["id"],"message_id":ids[0]}]
        latest=self.store.append(c["id"],"assistant","result",summary_sources=sources)
        saved=create_backup_bytes(self.store)
        configure_summaries(self.store,enabled=True,rebuild=True)
        self.assertEqual(summary_status(self.store)["blocks"],0)
        restore_backup_bytes(self.store,saved)
        self.assertEqual(summary_status(self.store)["enabled"],0)
        self.assertEqual(summary_status(self.store)["blocks"],1)
        self.assertEqual(self.store.get(c["id"])["messages"][-1]["summary_sources"],sources)
        self.assertEqual(self.store.get(c["id"])["messages"][-1]["id"],latest)
        configure_summaries(self.store,enabled=True,rebuild=True)
        drain(self.store)
        self.assertEqual(summary_status(self.store)["covered"],32)

    def test_migration_and_long_source_tail(self):
        c=self.store.create()
        fill(self.store,c,15,"ack")
        self.assertFalse(advance_summary(self.store))
        marker="Осталось проверить MEGA_FINAL."
        mid=self.store.append(c["id"],"user","x "*5000+"\n"+marker)
        drain(self.store)
        nodes=list_summaries(self.store,roots=False)["summaries"]
        self.assertTrue(any(e["message_id"]==mid and marker in e["text"] for n in nodes for e in n["entries"]))
        with self.store.connect() as db:
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'summary_%'").fetchall():
                db.execute("DROP TRIGGER "+row["name"])
            for name in ("summary_nodes","summary_state","summary_settings"):
                db.execute("DROP TABLE "+name)
            db.execute("ALTER TABLE messages DROP COLUMN summary_sources")
        self.store=Store(self.store.path)
        self.assertEqual(summary_status(self.store)["waiting"],16)
        drain(self.store)
        self.assertEqual(summary_status(self.store)["covered"],16)
        self.assertEqual(len(self.store.get(c["id"])["messages"][-1]["content"]),10001+len(marker))

    def test_worker_waits_for_idle_and_uses_independent_lock(self):
        c=self.store.create()
        fill(self.store,c,BLOCK_SIZE,"WORKER")
        active={c["id"]}
        lock=threading.Lock()
        worker=SummaryWorker(self.store,lock,active)
        try:
            time.sleep(.15)
            self.assertEqual(summary_status(self.store)["covered"],0)
            active.clear()
            worker.notify()
            deadline=time.monotonic()+3
            while time.monotonic()<deadline and not summary_status(self.store)["covered"]:
                time.sleep(.03)
            self.assertEqual(summary_status(self.store)["covered"],BLOCK_SIZE)
            self.assertEqual(worker.error,"")
        finally:
            worker.close()
        self.assertFalse(worker.thread.is_alive())

    def test_large_project_file_read_range(self):
        root=Path(self.temp.name)
        path=root/"large.py"
        path.write_text("x"*100+"\n"*1+"# filler\n"*12000+"TARGET = 1\n",encoding="utf-8")
        self.assertIn("error",execute_agent_tool("read_project_file",{"path":"large.py"},root))
        match=execute_agent_tool("search_project_files",{"query":"TARGET"},root)["results"][0]
        result=execute_agent_tool("read_project_file",{"path":"large.py","start_line":match["line"],"line_count":10},root)
        self.assertIn("TARGET = 1",result["content"])


class SummaryApiTests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_app.Tests()
        self.fixture.setUp()
        self.fixture.server.summaries.close()
        self.store=self.fixture.server.store
        self.call=self.fixture.call

    def tearDown(self):
        self.fixture.tearDown()

    def test_api_auth_resume_sources_disable_and_rebuild(self):
        with self.assertRaises(HTTPError) as error:
            self.call("/api/memory/summaries",authorized=False)
        self.assertEqual(error.exception.code,403)
        pa=self.store.save_project("Alpha")["id"]
        pb=self.store.save_project("Beta")["id"]
        old=self.store.create(project_id=pa)
        fill(self.store,old,64,"ALPHACHECK")
        fill(self.store,self.store.create(project_id=pb),64,"BETACHECK")
        drain(self.store)
        data=self.call("/api/memory/summaries?project_id="+str(pa))
        self.assertEqual(data["status"]["covered"],128)
        self.assertEqual({n["chat_id"] for n in data["summaries"]},{old["id"]})
        self.assertTrue(self.call("/api/memory/summaries?q=alphacheck")["summaries"])
        target=self.store.create(project_id=pa,model="mock:8b")
        frames=[json.loads(line) for line in self.call("/api/chats/"+target["id"]+"/send","POST",{"message":"Где мы остановились?","model":"mock:8b"},raw=True).splitlines()]
        done=next(f for f in frames if f["type"]=="done")
        self.assertTrue(done["summary_sources"])
        self.assertEqual({x["chat_id"] for x in done["summary_sources"]},{old["id"]})
        system=self.fixture.provider.last_messages[0]["content"]
        self.assertIn("КОНСПЕКТ ИСТОРИИ",system)
        self.assertIn("ALPHACHECK",system)
        self.assertNotIn("BETACHECK",system)
        self.assertEqual(self.store.get(target["id"])["messages"][-1]["summary_sources"],done["summary_sources"])
        with self.assertRaises(HTTPError) as err:
            self.call("/api/memory/summaries","POST",{"rebuild":True})
        self.assertEqual(err.exception.code,400)
        self.call("/api/memory/summaries","POST",{"enabled":False})
        fresh=self.store.create(project_id=pa,model="mock:8b")
        self.call("/api/chats/"+fresh["id"]+"/send","POST",{"message":"ALPHACHECK","model":"mock:8b"},raw=True)
        self.assertNotIn("КОНСПЕКТ ИСТОРИИ",self.fixture.provider.last_messages[0]["content"])
        self.assertIn("АРХИВ ДИАЛОГОВ",self.fixture.provider.last_messages[0]["content"])
        status=self.call("/api/memory/summaries","POST",{"enabled":True,"rebuild":True,"confirm":True})
        self.assertEqual(status["blocks"],0)
        self.assertEqual(len(self.store.get(old["id"])["messages"]),64)
        drain(self.store)
        self.assertEqual(summary_status(self.store)["covered"],128)


if __name__=="__main__":
    unittest.main()
