"""Synthetic full HTTP dialogue-intent replay; optionally use installed models.

A sentinel checks routing/context construction, not linguistic intelligence.
Live mode uses the identical cases, a temporary database and bounded decoding.
"""
import argparse
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import Request, urlopen

from eidrum.provider import ModelProvider, OllamaProvider
from eidrum.server import Server

CHOICES=[("user","Выбери один код. Ответь только выбранным кодом, без пояснений."),
         ("assistant","1. RA-11\n2. BX-92\nКакой вариант выбираешь?")]
OFFER=[("user","Ответь только кодом, который ты предложишь вывести."),
       ("assistant","Следующий этап — вывести код ZK-71.")]
LONG=[("user","Сравни ноутбуки. Бюджет 5000. "+("описание "*400)+"Только локальные модели. Ответь на уточнение только кодом гарантии."),
      ("assistant","НАЧАЛО. "+("наполнитель "*300)+"Гарантию обозначает код QY-43. "+("наполнитель "*300)+"КОНЕЦ.")]
CASES=(
    ("direct_choice",CHOICES,(),"второй","selection",("BX-92 — ВЫБРАН ПОЛЬЗОВАТЕЛЕМ","без пояснений"),"BX-92"),
    ("clarified_choice",CHOICES,("да",),"2","selection",("BX-92 — ВЫБРАН ПОЛЬЗОВАТЕЛЕМ","без пояснений"),"BX-92"),
    ("invalid_choice",CHOICES,(),"вариант 9","clarify",(),"Какой вариант выбираешь?"),
    ("offer",OFFER,(),"д","ack",("Следующий этап","Ответь только кодом"),"ZK-71"),
    ("decline",OFFER,(),"нет","decline",(),"Хорошо, не буду продолжать это."),
    ("long_followup",LONG,(),"а про гарантию?","followup",("Бюджет 5000","Только локальные модели","QY-43"),"QY-43"),
    ("courtesy",LONG+[("user","спасибо"),("assistant","Пожалуйста!")],(),"а про гарантию?","followup",("Бюджет 5000","QY-43"),"QY-43"),
    ("continue",OFFER,(),"продолжай","ack",("Следующий этап","Ответь только кодом"),"ZK-71"),
)
# Additional controls for the execution contract: a known-language answer,
# genuine programming, and a literal amount from supplied data. Allowed
# answer forms are fixed before running; the original eight stay unchanged.
EXECUTION_CONTROLS=(
    ("translate",[("user","Переведи red на русский. Ответь только одним словом."),("assistant","Хочешь, я дам перевод одним словом?")],
     (),"д","ack",("Переведи red","Ответь только одним словом."),("красный","Красный")),
    ("python_line",[("user","Нужна строка Python, которая печатает HI. Ответь только кодом."),("assistant","Хочешь, я покажу одну строку Python?")],
     (),"да","ack",("строка Python","Ответь только кодом."),('print("HI")',"print('HI')",'```python\nprint("HI")\n```',"```python\nprint('HI')\n```")),
    ("amount",[("user","Из справочника: у модели A аренда 150 рублей, у B 200 рублей. Ответь только суммой в рублях без пояснений."),("assistant","У A 150 рублей, у B 200 рублей.")],
     (),"а у B?","followup",("200 рублей","Ответь только суммой"),("200 рублей","200 рублей.","200","200 ₽","200 руб.","200 руб")),
)

def answer_pass(output,expected):
    return output.strip() in (expected if isinstance(expected,tuple) else (expected,))

class Sentinel(ModelProvider):
    def __init__(self): self.calls=0; self.last=None
    def models(self): return ["mock:8b"]
    def stream(self,model,messages,tools=None):
        self.calls+=1; self.last=messages
        yield {"message":{"content":"SENTINEL"},"done":True}

class Controlled(OllamaProvider):
    def __init__(self):
        super().__init__()
        self.calls=0; self.last=None
    def stream(self,model,messages,tools=None,response_schema=None):
        import psutil
        live=self.loaded_models()
        if live is None or live-{model} or psutil.virtual_memory().available<2*1024**3:
            raise RuntimeError("Resource guard")
        if any(c.pid not in (None,os.getpid()) and c.status=="ESTABLISHED" and c.raddr and c.raddr.port==11434
               for c in psutil.net_connections(kind="tcp")):
            raise RuntimeError("Another Ollama client")
        if tools or response_schema: raise RuntimeError("Unexpected tools/schema")
        self.calls+=1; self.last=messages
        return self._chat_stream({"model":model,"messages":messages,"stream":True,"think":False,
            "keep_alive":"20s","options":{"temperature":0,"seed":42,"num_ctx":4096,"num_predict":128}})

def run(provider,models,live=False,cases=CASES):
    results=[]
    for model in models:
        if live:
            import psutil
            if provider.loaded_models()!=set() or psutil.virtual_memory().available<4*1024**3:
                raise RuntimeError("Ollama not idle or insufficient RAM; never unload a model")
            if model not in provider.model_digests(): raise ValueError("Exact installed model required")
        with tempfile.TemporaryDirectory(prefix="eidrum-intent-") as temp:
            server=Server(Path(temp)/"intent.sqlite3",provider,background_workers=False)
            thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
            def call(path,body,raw=False):
                req=Request(server.url+path,data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type":"application/json","Origin":server.url,"X-Eidrum-Token":server.token})
                with urlopen(req,timeout=120) as resp: text=resp.read().decode("utf-8")
                return [json.loads(line) for line in text.splitlines()] if raw else json.loads(text)
            try:
                for name,history,pre,prompt,focus,required,expected in cases:
                    chat=call("/api/chats",{"model":model})["id"]
                    for role,content in history: server.store.append(chat,role,content)
                    def send(message):
                        return call("/api/chats/"+chat+"/send",{"message":message,"model":model,"route":"auto",
                            "thinking":"off","review":"off","grounding":"auto"},raw=True)
                    for message in pre: send(message)
                    provider.last=None; calls=provider.calls; t=time.monotonic()
                    frames=send(prompt)
                    elapsed=round(time.monotonic()-t,4)
                    output="".join(f.get("text","") for f in frames if f["type"]=="delta")
                    done=next((x for x in reversed(frames) if x["type"]=="done"),{})
                    route=done.get("route",{}); calls=provider.calls-calls
                    archived=server.store.get(chat)["messages"][-2]["content"]==prompt if done else False
                    deterministic=focus in {"clarify","decline"}
                    structural=bool(done) and route.get("dialogue_focus")==focus and archived and (
                        calls==0 and answer_pass(output,expected) if deterministic else calls==1 and all(x in str(provider.last) for x in required))
                    row={"model":model,"case":name,"focus":route.get("dialogue_focus"),"wall_s":elapsed,
                         "inference_calls":calls,"structural_pass":structural,"exact_answer":answer_pass(output,expected) if live or deterministic else None,
                         "answer":output,"execution_contract":route.get("execution_contract",{})}
                    results.append(row); print(json.dumps(row,ensure_ascii=False),flush=True)
            finally:
                server.shutdown(); server.server_close(); thread.join(3)
        if live and model!=models[-1]: time.sleep(24)
    return results

if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--models",nargs="+",default=["mock:8b"]); p.add_argument("--live",action="store_true"); p.add_argument("--extended",action="store_true"); p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    if args.output.exists(): raise ValueError("New report filename required")
    results=run(Controlled() if args.live else Sentinel(),args.models,args.live,CASES+EXECUTION_CONTROLS if args.extended else CASES)
    args.output.write_text(json.dumps({"complete":True,"live":args.live,"results":results},ensure_ascii=False,indent=2),encoding="utf-8")
