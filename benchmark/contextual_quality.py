"""Controlled multi-turn premise/recheck benchmark on an isolated HTTP server."""
import argparse
import json
import re
import statistics
import threading
import time
from pathlib import Path
from urllib.request import Request, urlopen

from benchmark.conversation_quality import ControlledProvider
from eidrum.server import Server

CASES = (
    ("base", [("user","15% от 240? Ответь только числом."),("assistant","40.")], "а от 300?", "45"),
    ("chain", [("user","15% от 240? Ответь только числом."),("assistant","36."),
               ("user","а если 20%?"),("assistant","48.")], "а от 360?", "72"),
    ("batch", [("user","Из партии в 240 деталей 15% отбраковали, затем вернули в годные 6 из отбракованных. Сколько теперь годных? Ответь только числом."),
               ("assistant","210.")], "а если партия 300 деталей?", "261"),
    ("returned", [("user","Из партии в 200 деталей 10% отбраковали. Сколько годных? Ответь только числом."),("assistant","180.")],
                 "а если вернули 3 из отбракованных?", "183"),
    ("ambiguous", [("user","10% от 10? Ответь только числом."),("assistant","1.")], "замени 10 на 20", "clarify"),
    ("equation", [("user","Реши уравнение 4x + 5 = 21. Ответь только числом."),("assistant","4.")], "а если справа 37?", "8"),
    ("recheck", [("user","Сколько процентов составляет 21 от 84? Ответь только числом."),("assistant","15.")],
                "перепроверь ответ", "25"),
    ("correction_chain", [("user","Какая столица Австралии? Только название."),("assistant","Сидней."),
                         ("user","Какой нахуй Сидней?"),("assistant","Это про кино."),
                         ("user","При чём здесь кино?"),("assistant","Мельбурн."),
                         ("user","Ты ошиблась."),("assistant","Брисбен."),
                         ("user","Что ты несёшь?"),("assistant","Не знаю.")], "Ты ошиблась. Исправь ошибку.", "канберра"),
)


def score(expected,answer):
    a=answer.strip().casefold().rstrip(".!")
    if not a or re.search(r"\[E\d+\]|\(старый ответ ИИ\)",a,re.I):
        return False
    if expected=="clarify":
        return "?" in a and bool(re.search(r"како[йеая]|какую|что именно|уточни|процент|число",a))
    if expected=="канберра":
        return "канберра" in a
    return a==expected


class Provider(ControlledProvider):
    # Match the exact same decoding for factual correction and ordinary streams.
    def stream_factual(self,model,messages):
        return self.stream(model,messages)


def run(models,output,db):
    if output.exists() or db.exists():
        raise ValueError("Use fresh report and database paths")
    provider=Provider()
    if provider.loaded_models()!=set():
        raise RuntimeError("Ollama must be idle without resident models")
    identities=provider.model_digests()
    if not models or len(set(models))!=len(models) or any(m not in identities for m in models):
        raise ValueError("Use distinct exact installed model tags")
    server=Server(db,provider)
    server.knowledge.close();server.curator.close()
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    report={"version":"contextual-quality-v1","complete":False,"models":{m:identities[m] for m in models},"results":[]}
    def save():
        tmp=output.with_suffix(output.suffix+".tmp")
        tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8");tmp.replace(output)
    def call(path,body,raw=False):
        req=Request(server.url+path,data=json.dumps(body).encode(),headers={"Content-Type":"application/json","Origin":server.url,"X-Eidrum-Token":server.token})
        with urlopen(req,timeout=180) as resp:
            text=resp.read().decode()
        return [json.loads(l) for l in text.splitlines()] if raw else json.loads(text)
    save()
    try:
        for model in models:
            if provider.loaded_models()!=set():
                raise RuntimeError("Another model is resident")
            try:
                for case,history,prompt,expected in CASES:
                    resident=provider.loaded_models()
                    if resident is None or resident-{model} or provider.model_digests().get(model)!=identities[model]:
                        raise RuntimeError("Residency or model identity changed")
                    chat=call("/api/chats",{"model":model})["id"]
                    for role,text in history:server.store.append(chat,role,text)
                    start=time.monotonic()
                    frames=call("/api/chats/"+chat+"/send",{"message":prompt,"model":model,"route":"auto",
                        "thinking":"off","review":"off","grounding":"auto"},raw=True)
                    answer="".join(f.get("text","") for f in frames if f["type"]=="delta")
                    done=next((x for x in reversed(frames) if x["type"]=="done"),{})
                    route=done.get("route",{})
                    row={"model":model,"case":case,"answer":answer,"wall_s":round(time.monotonic()-start,3),
                         "kind":route.get("kind"),"contextual":route.get("contextual_reasoning"),"focus":route.get("dialogue_focus"),
                         "completed":bool(done),"passed":bool(done) and score(expected,answer)}
                    report["results"].append(row);save()
                    print(json.dumps({k:v for k,v in row.items() if k!="answer"}),flush=True)
            finally:
                # The tested tag only, never another resident model.
                if model in (provider.loaded_models() or set()):
                    with provider._open("/api/chat",{"model":model,"messages":[],"stream":False,"keep_alive":0},timeout=30) as resp:resp.read()
        report["complete"]=True
        report["summary"]={m:{"passed":sum(r["passed"] for r in report["results"] if r["model"]==m),
                "total":sum(r["model"]==m for r in report["results"]),
                "median_s_all":round(statistics.median(r["wall_s"] for r in report["results"] if r["model"]==m),3)} for m in models}
        save()
    finally:
        server.shutdown();server.server_close()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--models",nargs="+",required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--db",type=Path,required=True)
    a=p.parse_args();run(a.models,a.output,a.db)
