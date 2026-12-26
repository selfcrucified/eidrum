"""Paired factual decoding calibration against an idle local Ollama.

Run the same script on baseline and candidate; --sweep additionally compares
seeded greedy, repetition penalty and sampling with the same prompts.
No user history, tool calls, production DB, or forced model unload.
"""
import argparse,json,time,tempfile,threading,os
from pathlib import Path
from urllib.request import Request,urlopen
import psutil
from eidrum.provider import OllamaProvider
from eidrum.server import Server

MODELS=["huihui_ai/qwen3-abliterated:8b","dolphin3:8b"]
CASES=[("capital","Какая столица Канады? Только название.","Оттава"),("capital2","Какая столица Австралии? Только название.","Канберра"),("symbol","Какой химический символ золота? Только символ.","Au"),("author","Кто написал роман «1984»? Только имя автора.","Джордж Оруэлл"),("definition","Что такое фотосинтез? Одно предложение.","")]
class Probe(OllamaProvider):
    def __init__(self):super().__init__(keep_alive="20s");self.mode="actual";self.payload=None;self.calls=0
    def _chat_stream(self,payload):
        if self.loaded_models() is None or self.loaded_models()-{payload["model"]} or psutil.virtual_memory().available<2*1024**3:raise RuntimeError("Resource guard")
        if any(c.pid not in (None,os.getpid()) and c.status=="ESTABLISHED" and c.raddr and c.raddr.port==11434 for c in psutil.net_connections(kind="tcp")):raise RuntimeError("Another Ollama client")
        self.calls+=1
        if self.mode!="actual":
            payload={**payload,"options":{**payload.get("options",{}),"seed":42,"num_ctx":4096}}
            if self.mode=="sample":
                payload["options"].update(temperature=.25,top_p=.9,repeat_penalty=1.15,repeat_last_n=128)
            elif self.mode=="penalty":
                payload["options"].update(repeat_penalty=1.18,repeat_last_n=128)
        self.payload=payload;self.final={}
        for chunk in super()._chat_stream(payload):
            if chunk.get("done"):self.final=chunk
            yield chunk
parser=argparse.ArgumentParser()
parser.add_argument("--models",nargs="+",default=MODELS)
parser.add_argument("--sweep",action="store_true")
parser.add_argument("--output",type=Path,required=True)
args=parser.parse_args()
if args.output.exists():raise ValueError("New report filename required")
p=Probe();results=[]
for model in args.models:
    if model not in p.model_digests():raise ValueError("Exact installed model required")
    if p.loaded_models()!=set() or psutil.virtual_memory().available<4*1024**3:raise RuntimeError("Ollama not idle")
    with tempfile.TemporaryDirectory(prefix="eidrum-decode-") as tmp:
        s=Server(Path(tmp)/"chat.sqlite3",p,background_workers=False)
        t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        def call(path,body,raw=False):
            req=Request(s.url+path,data=json.dumps(body).encode(),headers={"Content-Type":"application/json","Origin":s.url,"X-Eidrum-Token":s.token})
            with urlopen(req,timeout=120) as a:txt=a.read().decode()
            return [json.loads(l) for l in txt.splitlines()] if raw else json.loads(txt)
        try:
            for mode in (("actual","baseline","penalty","sample") if args.sweep else ("actual",)):
                p.mode=mode
                for name,prompt,expected in CASES:
                    c=call("/api/chats",{"model":model})["id"];before=p.calls;start=time.monotonic();p.final={};p.payload=None
                    frames=call("/api/chats/"+c+"/send",{"message":prompt,"model":model,"route":"auto","thinking":"off","review":"off","grounding":"auto"},True)
                    answer="".join(f.get("text","") for f in frames if f["type"]=="delta")
                    done=next((x for x in reversed(frames) if x["type"]=="done"),{})
                    row=dict(model=model,mode=mode,case=name,answer=answer[:350],chars=len(answer),exact=(answer.strip().rstrip(".").casefold()==expected.casefold() if expected else None),reason=p.final.get("done_reason"),tokens=p.final.get("eval_count"),wall=round(time.monotonic()-start,3),calls=p.calls-before,focus=done.get("route",{}).get("dialogue_focus"),options=(p.payload or {}).get("options"),guard=done.get("route",{}).get("generation_guard"),complete=bool(done))
                    results.append(row);print(json.dumps(row,ensure_ascii=True),flush=True)
        finally:s.shutdown();s.server_close();t.join(3)
    if model!=args.models[-1]:time.sleep(24)
args.output.write_text(json.dumps({"complete":True,"results":results},ensure_ascii=False,indent=2),encoding="utf-8")
