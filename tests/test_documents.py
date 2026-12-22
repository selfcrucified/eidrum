import base64
import io
import json
import sqlite3
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from eidrum.documents import (DOCUMENT_CHARS, CURRENT_FILE_CHARS, MAX_EXTRACTED,
    current_file_context, document_lines, extract_document, recall_documents)
from eidrum.recall import keywords
from eidrum.semantic import SemanticMemory
from eidrum.server import create_backup_bytes, restore_backup_bytes
from eidrum.storage import Store
from test_semantic import FakeEmbeddingProvider
import test_app


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "library.sqlite")
        self.folder = self.root / "attachments"
        self.folder.mkdir()
        self.project = self.store.save_project("FLOW")["id"]
        self.other = self.store.save_project("NOTES")["id"]

    def tearDown(self):
        self.temp.cleanup()

    def attach(self,chat,text,name="manual.txt",sent=True):
        path = self.folder / (str(len(list(self.folder.iterdir())))+".txt")
        path.write_text(text,encoding="utf-8")
        item = self.store.add_attachment(chat["id"],name,"text/plain",path,text)
        if sent:
            self.store.append(chat["id"],"user","Прочитай вложение",[item["id"]])
        return item

    def recall(self,chat,query="двигатель"):
        return recall_documents(self.store,chat,keywords(query))

    def test_project_persona_and_disabled_scopes_first_origin(self):
        public = self.store.create(project_id=self.project)
        shared = self.attach(public,"двигатель ALPHA")
        unsent = self.attach(public,"двигатель UNSENT",sent=False)
        self.attach(self.store.create(project_id=self.other),"двигатель OTHER")
        self.attach(self.store.create(),"двигатель GLOBAL")
        private = self.store.add_persona("NPC","private")
        npc = self.store.create(persona_profile_id=private["id"],project_id=self.project)
        secret = self.attach(npc,"двигатель SECRET")
        target = self.store.create(project_id=self.project)
        self.assertEqual({r["attachment_id"] for r in self.recall(target)},{shared["id"]})
        self.assertEqual({r["attachment_id"] for r in self.recall(npc)},{secret["id"]})
        self.store.update_persona(private["id"],memory_mode="mixed")
        mixed = self.store.create(persona_profile_id=private["id"],project_id=self.project)
        self.assertEqual({r["attachment_id"] for r in self.recall(mixed)},{shared["id"],secret["id"]})
        self.store.update_persona(private["id"],memory_mode="off")
        off = self.store.create(persona_profile_id=private["id"],project_id=self.project)
        local = self.attach(off,"двигатель OFF")
        self.assertEqual({r["attachment_id"] for r in self.recall(off)},{local["id"]})
        self.assertEqual(self.recall(self.store.create(persona_profile_id=private["id"],project_id=self.project)),[])
        # Reusing a prior private attachment after changing the NPC does not
        # silently publish the original across chats.
        npc = self.store.update(npc["id"],persona_profile_id=self.store.default_persona()["id"])
        self.store.append(npc["id"],"user","Вспомни этот документ",[secret["id"]])
        self.assertEqual({r["attachment_id"] for r in self.recall(target)},{shared["id"]})
        self.store.move_chat_to_project(public["id"],self.other)
        self.assertEqual(self.recall(target),[])
        self.assertIn(shared["id"],{r["attachment_id"] for r in self.recall(self.store.create(project_id=self.other))})
        self.assertNotIn(unsent["id"],[r["id"] for r in self.store.list_documents()["documents"]])

    def test_full_passage_coverage_bound_context_and_disable(self):
        chat = self.store.create()
        text = ("множество обычных строк для архива.\n"*4000)+"\nУникальный фиолетовый двигатель QUASAR."
        item = self.attach(chat,text,"huge.txt")
        target = self.store.create()
        records = self.recall(target,"фиолетовый QUASAR")
        self.assertIn("QUASAR",records[0]["content"])
        self.assertGreater(records[0]["offset"],100000)
        lines,sources = document_lines(records,keywords("фиолетовый QUASAR"))
        self.assertLessEqual(sum(len(x)+1 for x in lines),DOCUMENT_CHARS)
        self.assertEqual(sources[0]["id"],item["id"])
        file = self.store.get_attachments(chat["id"],[item["id"]])[0]
        content = current_file_context([file],"фиолетовый QUASAR")
        self.assertIn("QUASAR",content)
        self.assertIn("только выбранные фрагменты",content)
        self.assertLessEqual(len(content),CURRENT_FILE_CHARS)
        self.store.set_document_recall(item["id"],False)
        self.assertEqual(self.recall(target,"QUASAR"),[])
        self.assertTrue(self.recall(chat,"QUASAR"))
        self.store.set_document_recall(item["id"],True)
        self.assertTrue(self.recall(target,"QUASAR"))
        with self.store.connect() as db:
            db.execute("DROP TRIGGER IF EXISTS document_fts_insert")
            db.execute("DROP TRIGGER IF EXISTS document_fts_delete")
            db.execute("DROP TABLE IF EXISTS document_fts")
        self.assertTrue(self.recall(target,"QUASAR"))
        self.store.delete(chat["id"])
        self.assertEqual(self.recall(target,"QUASAR"),[])
        self.assertEqual(self.store.list_documents()["documents"],[])

    def test_semantics_backup_reextract_delete_and_reset(self):
        chat = self.store.create(project_id=self.project)
        item = self.attach(chat,"Мотоцикл Bajaj Pulsar NS200. Уникальный идентификатор KEEP_ME.")
        other = self.attach(self.store.create(project_id=self.other),"Мотоцикл SECRET")
        target = self.store.create(project_id=self.project)
        index = SemanticMemory(self.store,FakeEmbeddingProvider(),threading.Lock(),autostart=False)
        try:
            index.configure("mock-embedding:latest")
            with patch("eidrum.semantic.ram_pressure",return_value=False):
                while index.index_batch(): pass
                self.assertEqual(index.status()["document_passages"],2)
                self.assertEqual(index.status()["document_indexed"],2)
                _,_,docs=index.search(target,"двухколёсный",None,include_documents=True)
                self.assertEqual({r["attachment_id"] for r in docs},{item["id"]})
                _,_,docs=index.search(target,"двухколёсный",None,include_documents=True,exclude_document_ids=[item["id"]])
                self.assertEqual(docs,[])
                archive=create_backup_bytes(self.store)
                with zipfile.ZipFile(io.BytesIO(archive)) as backup:
                    db=sqlite3.connect(":memory:")
                    db.deserialize(backup.read("database.sqlite3"))
                    self.assertEqual(db.execute("SELECT count(*) FROM document_vectors").fetchone()[0],0)
                    self.assertEqual(db.execute("SELECT count(*) FROM document_passages").fetchone()[0],2)
                    db.close()
                self.store.set_document_recall(item["id"],False)
                self.assertEqual(index.search(target,"двухколёсный",None,include_documents=True)[2],[])
                self.assertEqual(index.status()["document_indexed"],1)
                self.store.set_document_recall(item["id"],True)
                while index.index_batch(): pass
                self.store.refresh_document_text(item["id"],"Кошка Снежинка","")
                self.assertEqual(index.search(target,"двухколёсный",None,include_documents=True)[2],[])
                self.assertEqual(self.recall(target,"KEEP_ME"),[])
                while index.index_batch(): pass
                self.assertEqual(index.search(target,"хвостатая",None,include_documents=True)[2][0]["attachment_id"],item["id"])
                restore_backup_bytes(self.store,archive)
                self.assertEqual(index.status()["document_indexed"],0)
                self.assertTrue(self.recall(target,"KEEP_ME"))
                while index.index_batch(): pass
                self.assertEqual(index.status()["document_indexed"],2)
                self.store.delete(chat["id"])
                self.assertEqual(index.status()["document_indexed"],1)
                self.assertEqual(index.search(target,"двухколёсный",None,include_documents=True)[2],[])
                index.configure("")
                with self.store.connect() as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM document_vectors").fetchone()[0],0)
                self.assertEqual(self.store.get_document(other["id"])["filename"],"manual.txt")
        finally:
            index.close()

    def test_legacy_first_origin_and_explicit_adoption(self):
        c=self.store.create()
        file=self.attach(c,"двигатель OLD")
        # Simulate the documented pre-document-memory schema: original
        # attachments and messages survive, no derived origin or index.
        with self.store.connect() as db:
            db.execute("UPDATE messages SET recall_scope=NULL WHERE chat_id=?",(c["id"],))
            for trigger in ("document_attachment_delete","document_passage_delete","document_origin_delete","document_disable_vectors","document_fts_insert","document_fts_delete"):
                db.execute("DROP TRIGGER IF EXISTS "+trigger)
            for table in ("document_fts","document_vectors","document_passages","document_origins","document_migration"):
                db.execute("DROP TABLE IF EXISTS "+table)
            db.execute("ALTER TABLE attachments DROP COLUMN recall_enabled")
            db.execute("ALTER TABLE attachments DROP COLUMN extraction_warning")
            db.execute("ALTER TABLE messages DROP COLUMN document_sources")
        self.store=Store(self.store.path)
        self.assertTrue(self.recall(c))
        target=self.store.create()
        self.assertEqual(self.recall(target),[])
        self.assertIsNone(self.store.get_document(file["id"])["recall_scope"])
        self.store.adopt_legacy_recall(c["id"])
        self.assertTrue(self.recall(target))
        self.store=Store(self.store.path)
        self.assertEqual(len(self.store.list_documents()["documents"]),1)

    def test_extraction_limits_and_unicode(self):
        text = "А"*100+ "\nстрока"
        self.assertEqual(extract_document("text.txt",text.encode("utf-16")),(text,""))
        extracted,warning=extract_document("large.txt",b"x"*(MAX_EXTRACTED+10))
        self.assertEqual(len(extracted),MAX_EXTRACTED)
        self.assertIn("ограничен",warning)
        self.assertFalse(extract_document("photo.png",b"fake")[0])
        self.assertIn("не извлекается",extract_document("photo.png",b"fake")[1])
        self.assertEqual(extract_document("text.txt","Русский текст".encode("cp1251"))[0],"Русский текст")


class DocumentAPITests(unittest.TestCase):
    setUp = test_app.Tests.setUp
    tearDown = test_app.Tests.tearDown
    call = test_app.Tests.call

    def test_api_roundtrip_file_memory_and_refs(self):
        project=self.call("/api/projects","POST",{"name":"FLOW"})["id"]
        other=self.call("/api/projects","POST",{"name":"NOTES"})["id"]
        def chat(p):
            return self.call("/api/chats","POST",{"model":"mock:8b","project_id":p})["id"]
        source,target,foreign = chat(project),chat(project),chat(other)
        text=("обычная строка документа.\n"*4800)+"\nНомер двигателя: XQ-9911."
        raw=text.encode("utf-8")
        attached=self.call("/api/chats/"+source+"/attachments","POST",{"filename":"engine.txt","data":base64.b64encode(raw).decode()})
        doc=attached["id"]
        self.assertGreater(attached["characters"],100000)
        self.assertEqual(self.call("/api/documents")["documents"],[])
        frame_data=self.call("/api/chats/"+source+"/send","POST",{"message":"Номер двигателя?","model":"mock:8b","attachments":[doc]},raw=True)
        self.assertIn("XQ-9911",self.provider.last_messages[-1]["content"])
        self.assertLess(len(self.provider.last_messages[-1]["content"]),CURRENT_FILE_CHARS+100)
        self.assertIn("engine.txt",self.call("/api/chats/"+source)["messages"][0]["attachment_names"])
        self.assertEqual(self.call("/api/documents?project_id="+str(project))["documents"][0]["id"],doc)
        self.assertEqual(self.call("/api/documents?project_id="+str(other))["documents"],[])
        with self.assertRaises(HTTPError) as err:
            self.call("/api/documents",authorized=False)
        self.assertEqual(err.exception.code,403)
        with self.assertRaises(HTTPError) as err:
            self.call("/api/documents/"+str(doc)+"/original",authorized=False,raw=True)
        self.assertEqual(err.exception.code,403)
        self.assertEqual(self.call("/api/documents/"+str(doc)+"/original",raw=True),raw)
        first=self.call("/api/documents/"+str(doc)+"/text")
        self.assertEqual(first["content"],text[:16000])
        self.assertEqual(self.call("/api/documents/"+str(doc)+"/text?offset="+str(first["next_offset"]))["content"],text[16000:32000])
        def send(c):
            payload=self.call("/api/chats/"+c+"/send","POST",{"message":"Какой номер двигателя?","model":"mock:8b"},raw=True)
            return self.provider.last_messages[0]["content"],[json.loads(line) for line in payload.splitlines()][-1]
        system,done=send(target)
        self.assertIn("XQ-9911",system)
        self.assertIn("АРХИВ ДОКУМЕНТОВ",system)
        self.assertEqual(done["documents"][0]["id"],doc)
        self.assertEqual(self.call("/api/chats/"+target)["messages"][-1]["document_sources"][0]["id"],doc)
        self.assertNotIn("XQ-9911",send(foreign)[0])
        self.call("/api/chats/"+foreign+"/send","POST",{"message":"Документ #"+str(doc),"model":"mock:8b"},raw=True)
        self.assertIn("не найден в доступной памяти",self.provider.last_messages[0]["content"])
        self.assertNotIn("engine.txt",self.provider.last_messages[0]["content"])
        self.call("/api/chats/"+target+"/send","POST",{"message":"Документ #"+str(doc),"model":"mock:8b"},raw=True)
        self.assertIn("engine.txt",self.provider.last_messages[0]["content"])
        self.assertEqual(self.call("/api/documents?q=%23"+str(doc))["documents"][0]["id"],doc)
        self.call("/api/documents/"+str(doc)+"/recall","POST",{"confirm":True,"enabled":False})
        fresh=chat(project)
        self.assertNotIn("АРХИВ ДОКУМЕНТОВ",send(fresh)[0])
        self.call("/api/documents/"+str(doc)+"/recall","POST",{"confirm":True,"enabled":True})
        self.server.store.refresh_document_text(doc,"truncated legacy","Старое извлечение")
        self.assertNotIn("XQ-9911",send(chat(project))[0])
        self.call("/api/documents/"+str(doc)+"/reextract","POST",{"confirm":True})
        self.assertIn("XQ-9911",send(chat(project))[0])
