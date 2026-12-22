import json
import tempfile
import unittest
from pathlib import Path

from eidrum.links import anchors,related_records,related_lines,LINK_CHARS,MAX_MATCHES
from eidrum.recall import keywords
from eidrum.server import create_backup_bytes,restore_backup_bytes
from eidrum.storage import Store
import test_app


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.temp.name)/"links.sqlite")

    def tearDown(self):
        self.temp.cleanup()

    def chat(self,**kw):
        return self.store.create(**kw)

    def put(self,chat,text,role="user"):
        return self.store.append(chat["id"],role,text)

    def retrieve(self,chat,prompt,before=None,recent=(),allow_facts=True):
        terms=keywords(prompt)
        raw=self.store.recall_messages(chat,terms,before_id=before)
        paths=related_records(self.store,chat,prompt,terms,raw,before,recent,allow_facts=allow_facts)
        lines,refs=related_lines(paths)
        return raw,paths,lines,refs

    def test_exact_name_links_disjoint_queries_and_not_first_name(self):
        a,b,wrong,t=[self.chat() for _ in range(4)]
        source=self.put(a,"Ремонт крыши согласован, мастер Иван Петров отвечает за сроки.")
        target=self.put(b,"Иван Петров подтвердил доставку материала к пятнице.")
        self.put(wrong,"Иван Сидоров купил велосипед.")
        raw,paths,lines,refs=self.retrieve(t,"Когда ремонт крыши?")
        self.assertEqual([r["id"] for r in raw],[source])
        self.assertEqual([r["message_id"] for r in refs],[target])
        self.assertEqual(refs[0]["source_id"],source)
        self.assertEqual(refs[0]["source_chat_id"],a["id"])
        self.assertIn("доставку материала к пятнице"," ".join(lines))
        self.assertNotIn("Сидоров"," ".join(lines))
        self.assertLessEqual(sum(len(x)+1 for x in lines),LINK_CHARS)

    def test_identifier_from_adjacent_answer_and_exact_phrase(self):
        a,b,wrong,t=[self.chat() for _ in range(4)]
        self.put(a,"Как называется узел резервного копирования?")
        reply=self.put(a,"Используем BACKUP_X47 для архива.","assistant")
        match=self.put(b,"BACKUP_X47 успешно прошёл стресс-тест.")
        self.put(wrong,"BACKUP_X470 сломан.")
        raw,paths,lines,refs=self.retrieve(t,"узел резервного копирования")
        self.assertEqual([r["message_id"] for r in refs],[match])
        self.assertEqual(refs[0]["source_id"],reply)

    def test_same_chat_followup_recovers_old_names(self):
        older,current=self.chat(),self.chat()
        mid=self.put(older,"Иван Петров приедет в пятницу.")
        recent_id=self.put(current,"Договорились с мастером Иван Петров.")
        self.put(current,"Поняла, запомнила.","assistant")
        recent=self.store.recent_messages(current["id"])
        # Direct term приедет already finds the old message, so use a query
        # without the original phrase to exercise the associative path.
        raw,paths,lines,refs=self.retrieve(current,"А когда он освободится?",recent_id,recent)
        self.assertIn(mid,[r["message_id"] for r in refs])
        self.assertEqual(refs[0]["source_id"],recent_id)
        self.assertNotIn(recent_id,[r["message_id"] for r in refs])
        # A new, explicitly distinct topic must not inherit the previous name.
        self.assertEqual(self.retrieve(current,"А когда открывается библиотека?",recent_id,recent)[3],[])

    def test_current_fact_bridge_version_precedence_and_no_historical(self):
        pa=self.store.save_project("FLOW")["id"]
        a=self.chat(project_id=pa);t=self.chat(project_id=pa)
        legacy=self.put(a,"NODE_OLD не работает.")
        actual=self.put(a,"NODE_NEW прошёл тестирование.")
        self.store.add_memory("Используем NODE_OLD",fact_key="узел архива")
        fact=self.store.add_memory("Используем NODE_NEW",fact_key="узел архива",project_id=pa)
        raw,paths,lines,refs=self.retrieve(t,"узел архива")
        self.assertNotIn(legacy,[r["message_id"] for r in refs])
        self.assertEqual([r["message_id"] for r in refs],[actual])
        self.assertEqual(refs[0]["source_kind"],"fact")
        self.assertEqual(refs[0]["source_id"],fact["id"])
        self.assertEqual(self.retrieve(t,"узел архива",allow_facts=False)[3],[])
        self.store.retire_memory(fact["id"])
        self.assertNotIn(actual,[r["message_id"] for r in self.retrieve(t,"узел архива")[3]])

    def test_private_project_and_unclassified_paths_rejected(self):
        p=self.store.save_project("One")["id"];other=self.store.save_project("Two")["id"]
        private=self.store.add_persona("Private","private")
        shared=self.chat(project_id=p)
        source=self.put(shared,"Ремонт: мастер Иван Петров отвечает.")
        valid=self.chat(project_id=p)
        good=self.put(valid,"Иван Петров подтвердил материал.")
        hidden=self.chat(project_id=p,persona_profile_id=private["id"])
        hidden_id=self.put(hidden,"Иван Петров PRIVATE_SECRET.")
        wrong=self.chat(project_id=other)
        wrong_id=self.put(wrong,"Иван Петров PROJECT_SECRET.")
        old=self.chat(project_id=p)
        old_id=self.put(old,"Иван Петров LEGACY_SECRET.")
        with self.store.connect() as db:
            db.execute("UPDATE messages SET recall_scope=NULL WHERE id=?",(old_id,))
        t=self.chat(project_id=p)
        raw,paths,lines,refs=self.retrieve(t,"Ремонт")
        self.assertEqual([r["message_id"] for r in refs],[good])
        self.assertFalse(any(x in " ".join(lines) for x in ("PRIVATE_SECRET","PROJECT_SECRET","LEGACY_SECRET")))
        # A caller cannot smuggle an ineligible seed into expansion.
        forged=[{"id":hidden_id,"content":"Ремонт Иван Петров","chat_id":hidden["id"]}]
        self.assertEqual(related_records(self.store,t,"ремонт",keywords("ремонт"),forged,None),[])
        self.store.move_chat_to_project(valid["id"],other)
        self.assertEqual(self.retrieve(t,"Ремонт")[3],[])
        self.store.update_persona(private["id"],memory_mode="off")
        self.assertEqual(self.retrieve(self.chat(project_id=p,persona_profile_id=private["id"]),"Ремонт")[3],[])

    def test_common_anchor_suppression_and_no_recursive_traversal(self):
        source=self.chat()
        self.put(source,"Ремонт планируется на объекте PROJECT_X.")
        for i in range(MAX_MATCHES+1):
            self.put(self.chat(),"PROJECT_X запись номер "+str(i))
        self.assertEqual(self.retrieve(self.chat(),"ремонт")[3],[])
        a,b,c,t=[self.chat() for _ in range(4)]
        self.put(a,"Разбор ошибки: сервис SERVICE_A.")
        link=self.put(b,"SERVICE_A интегрирован с SERVICE_B.")
        self.put(c,"SERVICE_B не запущен.")
        self.assertEqual([r["message_id"] for r in self.retrieve(t,"разбор ошибки")[3]],[link])

    def test_no_fts_falls_back_to_original_search(self):
        a,t=self.chat(),self.chat()
        mid=self.put(a,"Ремонт Иван Петров.")
        with self.store.connect() as db:
            for trigger in ("message_recall_insert","message_recall_delete","message_recall_update"):
                db.execute("DROP TRIGGER "+trigger)
            db.execute("DROP TABLE message_recall_fts")
        self.assertEqual([r["id"] for r in self.store.recall_messages(t,keywords("ремонт"))],[mid])
        self.assertEqual(self.retrieve(t,"ремонт")[3],[])

    def test_refs_persist_backup_and_migrate(self):
        a,b,t=self.chat(),self.chat(),self.chat()
        self.put(a,"Ремонт Иван Петров.")
        self.put(b,"Иван Петров доставка.")
        refs=self.retrieve(t,"ремонт")[3]
        self.assertTrue(refs)
        self.store.append(t["id"],"assistant","Ответ",recall_links=refs)
        archive=create_backup_bytes(self.store)
        self.assertEqual(self.store.get(t["id"])["messages"][-1]["recall_links"],refs)
        self.store.delete(t["id"])
        restore_backup_bytes(self.store,archive)
        self.assertEqual(self.store.get(t["id"])["messages"][-1]["recall_links"],refs)
        with self.store.connect() as db:
            db.execute("ALTER TABLE messages DROP COLUMN recall_links")
        self.store=Store(self.store.path)
        self.assertEqual(self.store.get(t["id"])["messages"][-1]["recall_links"],[])


class LinkApiTests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_app.Tests()
        self.fixture.setUp()
        self.store=self.fixture.server.store

    def tearDown(self):
        self.fixture.tearDown()

    def test_inference_context_and_persistent_refs(self):
        a,b,t=[self.store.create(model="mock:8b") for _ in range(3)]
        self.store.append(a["id"],"user","Ремонт согласован, мастер Иван Петров отвечает за сроки.")
        mid=self.store.append(b["id"],"user","Иван Петров подтвердил доставку к пятнице.")
        frames=[json.loads(line) for line in self.fixture.call("/api/chats/"+t["id"]+"/send","POST",
                 {"message":"Когда ремонт?","model":"mock:8b"},raw=True).splitlines()]
        done=next(f for f in frames if f["type"]=="done")
        self.assertEqual(done["recall_links"][0]["message_id"],mid)
        system=self.fixture.provider.last_messages[0]["content"]
        self.assertIn("СВЯЗАННЫЕ ВОСПОМИНАНИЯ",system)
        self.assertIn("не доказательство тождества",system)
        self.assertIn("доставку к пятнице",system)
        self.assertIn("АРХИВ ДИАЛОГОВ",system)
        self.assertEqual(self.store.get(t["id"])["messages"][-1]["recall_links"],done["recall_links"])


if __name__=="__main__":
    unittest.main()
