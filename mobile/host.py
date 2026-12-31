"""EIDRUM private mobile host: one loopback server and an outbound TLS bridge."""
from __future__ import annotations
import base64
import http.client
import json
import logging
from logging.handlers import RotatingFileHandler
import re
import ssl
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit
from eidrum.server import Server
from eidrum.__main__ import start_auto_backup

ROOT=Path(__file__).resolve().parents[1]
CONFIG=ROOT/"data"/"mobile-bridge.json"
PORT=8767
MAX_BODY=256*1024
MAX_RESPONSE=8*1024*1024
ID=re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
CHAT=re.compile(r"^/api/chats/[a-f0-9]{32}$")
SEND=re.compile(r"^/api/chats/[a-f0-9]{32}/send$")
READS={"/api/bootstrap","/api/models","/api/personas","/api/projects"}

def permitted(method,path):
    if not isinstance(path,str): return False
    return ((method=="GET" and (path in READS or CHAT.fullmatch(path))) or
            (method=="POST" and (path=="/api/chats" or SEND.fullmatch(path))) or
            (method=="PATCH" and CHAT.fullmatch(path)))

def sanitize(method,path,data):
    if method=="GET":
        if data is not None: raise ValueError("Unexpected GET body")
        return None
    if not isinstance(data,dict): raise ValueError("Expected object")
    if SEND.fullmatch(path):
        # Mobile client cannot start PC tools or agent mode through this bridge.
        allowed={"message","model","model_policy","review","thinking","thinking_depth","grounding"}
        if set(data)-allowed: raise ValueError("Unsupported mobile fields")
        out=dict(data,agent=False,route="auto",attachments=[])
    elif path=="/api/chats":
        if set(data)-{"model","project_id","persona_profile_id"}: raise ValueError("Unsupported fields")
        out=data
    elif method=="PATCH":
        if set(data)-{"model","persona_profile_id"}: raise ValueError("Unsupported fields")
        out=data
    else: raise ValueError("Unsupported route")
    encoded=json.dumps(out,ensure_ascii=False).encode("utf-8")
    if len(encoded)>MAX_BODY: raise ValueError("Request too large")
    return encoded

def load_config(path=CONFIG):
    cfg=json.loads(path.read_text(encoding="utf-8-sig"))
    url=urlsplit(cfg["url"])
    if (url.scheme!="wss" or url.hostname!="eidrum.hx-bureau.workers.dev" or
        url.path!="/bridge" or url.port is not None or url.username or url.password or url.query or url.fragment):
        raise ValueError("Incorrect bridge address")
    if not isinstance(cfg.get("agent_key"),str) or len(cfg["agent_key"])<43: raise ValueError("Missing agent key")
    return cfg

class Forwarder:
    def __init__(self,port,token):
        self.port=port
        self.origin=f"http://127.0.0.1:{port}"
        self.token=token
    def forward(self,message,emit,cancelled):
        rid=message.get("id")
        method,path=message.get("method"),message.get("path")
        started=False
        def start(status,ctype="application/json"):
            nonlocal started
            emit({"id":rid,"type":"start","status":status,"contentType":ctype})
            started=True
        def chunk(raw):
            if cancelled.is_set(): raise InterruptedError()
            emit({"id":rid,"type":"data","data":base64.b64encode(raw).decode("ascii")})
        def finish():
            if not cancelled.is_set(): emit({"id":rid,"type":"end"})
        def failure(status,msg):
            start(status);chunk(json.dumps({"error":msg},ensure_ascii=False).encode("utf-8"));finish()
        if not permitted(method,path):
            failure(403,"Маршрут запрещён");return
        try: encoded=sanitize(method,path,message.get("body"))
        except (ValueError,TypeError):
            failure(400,"Недопустимый запрос");return
        conn=http.client.HTTPConnection("127.0.0.1",self.port,timeout=175)
        try:
            headers={"X-Eidrum-Token":self.token,"Origin":self.origin}
            if encoded is not None:headers["Content-Type"]="application/json"
            conn.request(method,path,body=encoded,headers=headers)
            response=conn.getresponse()
            ctype=response.getheader("Content-Type","").split(";")[0]
            if ctype not in {"application/json","application/x-ndjson"}:raise ValueError("Unexpected content type")
            if path=="/api/bootstrap" and response.status==200:
                data=json.loads(response.read(MAX_RESPONSE+1))
                if not isinstance(data,dict):raise ValueError("Invalid bootstrap")
                data.pop("token",None)
                # The local token never crosses the bridge.
                raw=json.dumps(data,ensure_ascii=False).encode("utf-8")
                if len(raw)>MAX_RESPONSE:raise ValueError("Response too large")
                start(response.status)
                for i in range(0,len(raw),16384):chunk(raw[i:i+16384])
            else:
                start(response.status,ctype)
                total=0
                while not cancelled.is_set():
                    raw=response.read1(16384)
                    if not raw:break
                    total+=len(raw)
                    if total>MAX_RESPONSE:raise ValueError("Response too large")
                    chunk(raw)
            finish()
        except InterruptedError:pass
        except (OSError,ValueError,TypeError,http.client.HTTPException):
            if not cancelled.is_set():
                if started:emit({"id":rid,"type":"error"})
                else:failure(503,"Локальный EIDRUM недоступен")
        finally:conn.close()

def run_bridge(server,cfg,stop_event=None):
    import websocket
    stop_event = stop_event if stop_event is not None else threading.Event()
    forwarder=Forwarder(server.server_port,server.token)
    backoff=2
    slots=threading.BoundedSemaphore(4)
    while not stop_event.is_set():
        jobs={}
        mutex=threading.Lock()
        send_lock=threading.Lock()
        def send(ws,message,send_lock=send_lock):
            with send_lock:ws.send(json.dumps(message,ensure_ascii=False,separators=(",",":")))
        def on_message(ws,raw):
            if stop_event.is_set() or not isinstance(raw,str) or len(raw)>MAX_BODY+2048:return
            try:m=json.loads(raw)
            except ValueError:return
            if not isinstance(m,dict) or not isinstance(m.get("id"),str) or not ID.fullmatch(m["id"]):return
            rid=m["id"]
            with mutex:
                if m.get("type")=="cancel":
                    if rid in jobs:jobs[rid].set()
                    return
                if rid in jobs:return
                if not slots.acquire(False):
                    try:send(ws,{"id":rid,"type":"start","status":503,"contentType":"application/json"});send(ws,{"id":rid,"type":"data","data":base64.b64encode(b'{"error":"Dude busy"}').decode()});send(ws,{"id":rid,"type":"end"})
                    except (OSError,websocket.WebSocketException):pass
                    return
                event=threading.Event();jobs[rid]=event
            def work(m=m,ws=ws,event=event,rid=rid,jobs=jobs,mutex=mutex,send=send):
                try:forwarder.forward(m,lambda msg:send(ws,msg),event)
                except (OSError,websocket.WebSocketException):pass
                finally:
                    with mutex:jobs.pop(rid,None)
                    slots.release()
            threading.Thread(target=work,daemon=True,name="eidrum-mobile-request").start()
        def disconnected(*_):
            with mutex:
                for event in jobs.values():event.set()
            logging.info("Mobile bridge disconnected")
        def opened(ws):
            if stop_event.is_set():ws.close()
            else:logging.info("Mobile bridge connected")
        app=websocket.WebSocketApp(cfg["url"],header={"Authorization":"Bearer "+cfg["agent_key"]},
            on_message=on_message,on_close=disconnected,on_open=opened,
            on_error=lambda _,error:logging.warning("Mobile transport error: %s",type(error).__name__))
        connection_done=threading.Event()
        def watch_stop(connection,done):
            while not done.wait(0.1):
                if stop_event.is_set():
                    try:connection.close()
                    except (OSError,websocket.WebSocketException):pass
                    return
        watcher=threading.Thread(target=watch_stop,args=(app,connection_done),daemon=True,name="eidrum-bridge-stop")
        watcher.start()
        started=time.monotonic()
        try:app.run_forever(ping_interval=25,ping_timeout=10,sslopt={"cert_reqs":ssl.CERT_REQUIRED,"check_hostname":True})
        except (OSError,websocket.WebSocketException):pass
        finally:
            connection_done.set()
            disconnected()
            watcher.join()
        if time.monotonic()-started>60:backoff=2
        if stop_event.wait(backoff):break
        backoff=min(backoff*2,60)
    # No new connection or callback can admit work. Wait for all admitted
    # forwarding workers, including workers left from earlier connections.
    # A slow worker must keep local maintenance blocked rather than be killed.
    for _ in range(4):slots.acquire()
    for _ in range(4):slots.release()

def main():
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s",handlers=[RotatingFileHandler(ROOT/"data"/"mobile-bridge.log",maxBytes=512*1024,backupCount=2,encoding="utf-8")])
    cfg=load_config()
    # Do not silently run another instance if the ordinary desktop backend is active.
    import psutil
    own_pids = {p.pid for p in psutil.Process().parents()} | {psutil.Process().pid}
    for p in psutil.process_iter(["cmdline","pid"]):
        try:
            args=p.info["cmdline"] or []
            if "-m" in args and ("eidrum" in args or "mobile.host" in args) and p.info["pid"] not in own_pids:
                raise RuntimeError("Close the existing EIDRUM instance before starting mobile host.")
        except (psutil.NoSuchProcess,psutil.AccessDenied):pass
    server=Server(ROOT/"data"/"chat.sqlite3",port=PORT)
    worker=threading.Thread(target=server.serve_forever,daemon=True,name="eidrum-mobile-server")
    worker.start()
    stop,backup=start_auto_backup(server)
    logging.info("EIDRUM local backend listening on 127.0.0.1:%s",PORT)
    try:run_bridge(server,cfg)
    finally:
        stop.set();backup.join(timeout=2);server.shutdown();server.server_close()
if __name__=="__main__":main()
