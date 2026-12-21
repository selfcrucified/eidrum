import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from hxai.provider import OllamaProvider, ModelProvider
from hxai.server import Server
from hxai.storage import Store

class FakeProvider(ModelProvider):
    def __init__(self):
        self.last_messages = None
    def models(self): return ["mock:8b"]
    def stream(self,model,messages):
        self.last_messages = list(messages)
        assert messages[0]["role"] == "system"
        assert messages[-1]["role"] == "user"
        yield {"message":{"content":"Привет"},"done":False}
        yield {"message":{"content":"!"},"done":True,"eval_count":2,"eval_duration":1_000_000_000}

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"test.sqlite"
        self.provider=FakeProvider()
        self.server=Server(self.path,self.provider)
        self.thread=threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.token=self.call("/api/bootstrap")["token"]
    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()
    def call(self,path,method="GET",value=None,authorized=True,raw=False):
        headers={}
        data=None
        if method!="GET":
            headers={"Content-Type":"application/json","Origin":self.server.url}
            if authorized:headers["X-HX-Token"]=self.token
            data=json.dumps(value or {}).encode()
        with urlopen(Request(self.server.url+path,data=data,headers=headers,method=method),timeout=10) as res:
            content=res.read()
            return content if raw else json.loads(content)
    def create(self):
        return self.call("/api/chats","POST",{"model":"mock:8b","persona":"Кратко"})["id"]
    def test_api_roundtrip(self):
        self.assertIn(b"HX AI",self.call("/",raw=True))
        self.assertEqual(self.call("/api/models")["models"],["mock:8b"])
        chat=self.create()
        self.call("/api/chats/"+chat,"PATCH",{"persona":"Прямо"})
        result=self.call("/api/chats/"+chat+"/send","POST",{"message":"Проверка","model":"mock:8b"},raw=True)
        frames=[json.loads(line) for line in result.splitlines()]
        self.assertEqual(frames[0],{"type":"delta","text":"Привет"})
        self.assertEqual(frames[-1],{"type":"done","tokens_per_second":2.0})
        # The current user prompt must occur exactly once in model context.
        self.assertEqual(self.provider.last_messages,[
            {"role":"system","content":"Прямо"},
            {"role":"user","content":"Проверка"},
        ])
        stored=Store(self.path).get(chat)
        self.assertEqual([x["content"] for x in stored["messages"]],["Проверка","Привет!"])
        self.assertEqual(stored["persona"],"Прямо")
        self.call("/api/chats/"+chat,"DELETE")
        self.assertEqual(self.call("/api/bootstrap")["chats"],[])
    def test_reject_unauthorized(self):
        with self.assertRaises(HTTPError) as ctx:
            self.call("/api/chats","POST",{},authorized=False)
        self.assertEqual(ctx.exception.code,403)
    def test_reject_missing_model(self):
        chat=self.create()
        with self.assertRaises(HTTPError) as ctx:
            self.call("/api/chats/"+chat+"/send","POST",{"message":"Test","model":"unknown:1b"})
        self.assertEqual(ctx.exception.code,400)
        self.assertEqual(self.call("/api/chats/"+chat)["messages"],[])
    def test_cloud_filter(self):
        self.assertFalse(OllamaProvider.local_candidate({"name":"model:cloud"}))
        self.assertFalse(OllamaProvider.local_candidate({"name":"x:8b-cloud"}))
        self.assertFalse(OllamaProvider.local_candidate({"name":"custom:latest","remote_model":"cloud"}))
        self.assertTrue(OllamaProvider.local_candidate({"name":"qwen3:8b"}))
    def test_invalid_host(self):
        request=Request(self.server.url+"/api/bootstrap",headers={"Host":"example.com"})
        with self.assertRaises(HTTPError) as ctx:
            urlopen(request)
        self.assertEqual(ctx.exception.code,403)

if __name__=="__main__":unittest.main()
