import base64
import http.server
import json
import threading
import unittest
from mobile.host import Forwarder, permitted, sanitize

CHAT="a"*32
class Local(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        if self.headers.get("X-Eidrum-Token")!="local-test-token":self.send_error(403);return
        payload=json.dumps({"token":"local-test-token","chats":[],"projects":[]}).encode()
        self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(payload)));self.end_headers();self.wfile.write(payload)
    def do_POST(self):
        expected=f"http://127.0.0.1:{self.server.server_port}"
        self.server.captured=(self.headers.get("Host"),self.headers.get("Origin"),self.headers.get("X-Eidrum-Token"),json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        assert self.headers["Origin"]==expected
        self.send_response(200);self.send_header("Content-Type","application/x-ndjson");self.end_headers()
        self.wfile.write(b'{"type":"delta","text":"test"}\n');self.wfile.flush()
        self.wfile.write(b'{"type":"done"}\n');self.wfile.flush()

class MobileHostTests(unittest.TestCase):
    def setUp(self):
        self.server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Local)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.forwarder=Forwarder(self.server.server_port,"local-test-token")
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join()
    def request(self,method,path,body=None):
        messages=[]
        self.forwarder.forward(dict(id="test",method=method,path=path,body=body),messages.append,threading.Event())
        raw=b"".join(base64.b64decode(m["data"]) for m in messages if m["type"]=="data")
        return messages,raw
    def test_strips_local_token(self):
        frames,body=self.request("GET","/api/bootstrap")
        self.assertEqual(frames[0]["status"],200)
        self.assertNotIn("token",json.loads(body))
        self.assertEqual(frames[-1]["type"],"end")
    def test_stream_and_local_checks(self):
        frames,body=self.request("POST","/api/chats/"+CHAT+"/send",{"message":"test","model":"fake"})
        self.assertEqual(frames[0]["contentType"],"application/x-ndjson")
        self.assertEqual([json.loads(l)["type"] for l in body.splitlines()],["delta","done"])
        host,origin,token,data=self.server.captured
        self.assertEqual(host,f"127.0.0.1:{self.server.server_port}")
        self.assertEqual(origin,"http://"+host);self.assertEqual(token,"local-test-token")
        self.assertIs(data["agent"],False);self.assertEqual(data["route"],"auto")
    def test_no_pc_tools_or_backup(self):
        for method,path in [("POST","/api/tools/launch"),("GET","/api/backup/export"),("POST","/api/agent/tasks"),("DELETE","/api/chats/"+CHAT),("GET","http://example.test/"),("GET","/api/bootstrap?token=1")]:
            self.assertFalse(permitted(method,path));frames,_=self.request(method,path);self.assertEqual(frames[0]["status"],403)
    def test_no_agent_elevation(self):
        for body in [{"agent":True},{"route":"agent"},{"attachments":[1]}]:
            with self.assertRaises(ValueError):sanitize("POST","/api/chats/"+CHAT+"/send",body)
        self.assertTrue(permitted("PATCH","/api/chats/"+CHAT))
    def test_bad_body(self):
        with self.assertRaises(ValueError):sanitize("GET","/api/bootstrap",{})
        with self.assertRaises(ValueError):sanitize("POST","/api/chats",{"unexpected":True})
if __name__=="__main__":unittest.main()
