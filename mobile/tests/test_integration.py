"""Real EIDRUM HTTP server with a synthetic provider and isolated SQLite data."""
import base64
import json
import tempfile
import threading
import unittest
from pathlib import Path
from eidrum.provider import ModelProvider
from eidrum.server import Server
from mobile.host import Forwarder

class Provider(ModelProvider):
    def models(self):return ["mock:8b"]
    def stream(self,model,messages,tools=None):
        yield {"message":{"content":"Мобильный ответ"},"done":False}
        yield {"message":{"content":" готов."},"done":True,"eval_count":3,"eval_duration":1_000_000_000}

class Integration(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.server=Server(Path(self.temp.name)/"test.sqlite3",Provider(),background_workers=False)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.bridge=Forwarder(self.server.server_port,self.server.token)
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.temp.cleanup()
    def call(self,method,path,body=None):
        frames=[]
        self.bridge.forward(dict(id="test",method=method,path=path,body=body),frames.append,threading.Event())
        raw=b"".join(base64.b64decode(x["data"]) for x in frames if x["type"]=="data")
        self.assertIn(frames[0]["status"],(200,201),raw)
        self.assertEqual(frames[-1]["type"],"end")
        return raw
    def test_mobile_chat_shared_store(self):
        self.assertEqual(json.loads(self.call("GET","/api/models"))["models"],["mock:8b"])
        bootstrap=json.loads(self.call("GET","/api/bootstrap"))
        self.assertNotIn("token",bootstrap)
        chat=json.loads(self.call("POST","/api/chats",{"model":"mock:8b","project_id":None,"persona_profile_id":bootstrap["default_persona_id"]}))
        path="/api/chats/"+chat["id"]
        raw=self.call("POST",path+"/send",{"message":"Привет","model":"mock:8b","review":"off","grounding":"off","thinking":"off"})
        frames=[json.loads(line) for line in raw.splitlines() if line]
        self.assertTrue(any(f["type"]=="done" for f in frames),frames)
        self.assertIn("Мобильный ответ","".join(f["text"] for f in frames if f["type"]=="delta"))
        stored=json.loads(self.call("GET",path))
        self.assertEqual(stored["messages"][0]["content"],"Привет")
        self.assertIn("Мобильный ответ",stored["messages"][-1]["content"])
if __name__=="__main__":unittest.main()
