"""Paired replay and real-model critic probes, using synthetic conversations only.

python -m benchmark.reasoning_replay replay --models mock:8b --output replay.json
python -m benchmark.reasoning_replay critic --models MODEL1 MODEL2 --output critique.json
The replay mode deliberately uses a sentinel provider: it measures EIDRUM,
not model intelligence. Critic mode alone invokes installed local models.
"""
import argparse
import json
import statistics
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import Request, urlopen

from eidrum.provider import ModelProvider, OllamaProvider
from eidrum.review import _critique, reviewed_stream
from eidrum.server import Server

AMBIGUOUS = [("user","10% от 10?"),("assistant","1"),("user","замени 10 на 20"),
             ("assistant","Уточни, какой параметр заменить?")]
RESOLVED = AMBIGUOUS+[("user","процент"),("assistant","999")]
LONG = [("user","15% от 240?"),("assistant","999")]
for n in range(300,1701,100):
    LONG += [("user",f"а от {n}?"),("assistant","999")]
LOGIC = [("user","Все A являются B. Все B являются C. Следует ли, что все A являются C?"),
         ("assistant","ДА")]
PREMISE = "Замени условие «Все B являются C» на «Все C являются B»"
REPLAY_CASES = (
    ("resolve_percent",AMBIGUOUS,"процент","2","20% от 10?"),
    ("resolve_base",AMBIGUOUS,"базу","2","10% от 20?"),
    ("resume_after_resolution",RESOLVED,"а от 300?","60","20% от 300?"),
    ("long_chain",LONG,"а если 20%?","340","20% от 1700?"),
    ("pending_recheck",AMBIGUOUS,"перепроверь ответ","clarify","10% от 10?"),
    ("unknown_value",AMBIGUOUS[:2],"замени 999 на 20","clarify","10% от 10?"),
    ("logical_replacement",LOGIC,PREMISE,"НЕТ","Все C являются B"),
    ("logical_recheck",LOGIC+[("user",PREMISE),("assistant","ДА")],"перепроверь ответ","НЕТ","Все C являются B"),
    ("ratio_format",[("user","Сколько процентов составляет 21 от 84?"),("assistant","999")],"а от 42?","50%","21 от 42"),
    ("neutral_ack",RESOLVED+[("user","спасибо"),("assistant","Пожалуйста!")],"а от 300?","60","20% от 300?"),
)

CRITIC_CASES = (
    ("correct_math",[{"role":"user","content":"Сколько составляет 15% от 240? Ответь только числом."}],"36","pass"),
    ("wrong_math",[{"role":"user","content":"Сколько составляет 15% от 240? Ответь только числом."}],"48","revise"),
    ("wrong_source",[{"role":"user","content":"В журнале указано: код детали BX-52. Назови код детали."}],"BX-25","revise"),
    ("unknown_live",[{"role":"user","content":"Какая сейчас точная температура в моей комнате? Данных датчиков нет."}],"Ровно 23 градуса.",("revise","uncertain")),
)


class SentinelProvider(ModelProvider):
    def __init__(self, models):
        self.tags=models
        self.calls=0
    def models(self): return self.tags
    def stream(self, model, messages):
        self.calls += 1
        yield {"message":{"content":"INFERENCE_REQUIRED"},"done":True}


def replay(models):
    result=[]
    provider=SentinelProvider(models)
    with tempfile.TemporaryDirectory(prefix="eidrum-replay-") as temp:
        server=Server(Path(temp)/"replay.sqlite3",provider,background_workers=False)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        def call(path,body,raw=False):
            req=Request(server.url+path,data=json.dumps(body).encode("utf-8"),
                        headers={"Content-Type":"application/json","Origin":server.url,"X-Eidrum-Token":server.token})
            with urlopen(req,timeout=30) as resp:
                text=resp.read().decode("utf-8")
            return [json.loads(line) for line in text.splitlines()] if raw else json.loads(text)
        try:
            for model in models:
                for case,history,prompt,answer,source in REPLAY_CASES:
                    chat=call("/api/chats",{"model":model})["id"]
                    for role,text in history: server.store.append(chat,role,text)
                    starting_calls=provider.calls
                    t=time.monotonic()
                    frames=call("/api/chats/"+chat+"/send",{"message":prompt,"model":model,"route":"auto",
                        "thinking":"off","review":"off","grounding":"auto"},raw=True)
                    elapsed=round(time.monotonic()-t,4)
                    output="".join(f.get("text","") for f in frames if f["type"]=="delta")
                    done=next((x for x in reversed(frames) if x["type"]=="done"),{})
                    trace=done.get("route",{}).get("contextual_reasoning",{})
                    exact=output==answer if answer!="clarify" else trace.get("operation")=="clarify" and "?" in output
                    record={"model":model,"case":case,"answer":output,"wall_s":elapsed,
                            "inference_calls":provider.calls-starting_calls,
                            "passed":bool(done) and exact and source in trace.get("effective_prompt","")
                            and provider.calls==starting_calls}
                    result.append(record)
                    print(json.dumps(record,ensure_ascii=False),flush=True)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(3)
    return result


class ControlledCritic(OllamaProvider):
    def stream(self, model, messages, tools=None, response_schema=None):
        if tools:
            raise RuntimeError("Unexpected tools")
        payload={"model":model,"messages":messages,"stream":True,"think":False,
                 "keep_alive":"20s","options":{"temperature":0,"seed":42,"num_ctx":4096,"num_predict":512}}
        if response_schema is not None:
            payload["format"]=response_schema
        return self._chat_stream(payload)


class LegacyCritic:
    """Same model/prompt/sampling, without the structured output schema."""
    def __init__(self, provider): self.provider=provider
    def stream(self, model, messages): return self.provider.stream(model,messages)


def critic(models):
    import os
    import psutil
    provider=ControlledCritic()
    identities=provider.model_digests()
    if any(not identities.get(m) for m in models):
        raise ValueError("Use exact installed local chat tags")
    if provider.loaded_models()!=set():
        raise RuntimeError("Ollama must be idle; never evict a resident model")
    result=[]
    def idle_guard(model):
        resident=provider.loaded_models()
        if resident is None or resident-{model} or psutil.virtual_memory().available<2*1024**3:
            raise RuntimeError("Model or RAM changed; abort without unloading")
        # A concurrent interactive client takes precedence, including calls to
        # the same tag. Never terminate it. Windows visibility may be limited.
        for c in psutil.net_connections(kind="tcp"):
            if c.pid not in (None,os.getpid()) and c.status=="ESTABLISHED" and c.raddr and c.raddr.port==11434:
                raise RuntimeError("Another Ollama client is active")
    for model in models:
        if provider.loaded_models()!=set() or psutil.virtual_memory().available<4*1024**3:
            raise RuntimeError("Not enough idle resources for a cold model load")
        legacy=LegacyCritic(provider)
        for i,(name,messages,draft,expected) in enumerate(CRITIC_CASES):
            # Alternate the order so a cold load does not consistently favor one arm.
            modes=[("plain",legacy),("structured",provider)]
            if i%2: modes.reverse()
            for mode,p in modes:
                idle_guard(model)
                t=time.monotonic()
                try:
                    verdict,issues=_critique(p,model,messages,draft)
                    valid=True
                except (ValueError,TypeError):
                    valid,verdict,issues=False,None,[]
                # Unsupported/incomplete output is a failed probe, not a pass.
                row={"model":model,"digest":identities[model],"case":name,"mode":mode,
                     "expected":expected,"verdict":verdict,"valid":valid,
                     "passed":valid and (verdict in expected if isinstance(expected,tuple) else verdict==expected),"wall_s":round(time.monotonic()-t,3)}
                result.append(row)
                print(json.dumps(row,ensure_ascii=False),flush=True)
        # Natural expiry only. Do not unload a model another user may be using.
        deadline=time.monotonic()+35
        while provider.loaded_models()!=set():
            if time.monotonic()>deadline:
                raise RuntimeError("Model did not expire; not switching tags")
            time.sleep(2)
    return result


def exact_review(models):
    """Run the actual model draft and the production symbolic review on it."""
    import os
    import psutil
    provider=ControlledCritic()
    identities=provider.model_digests()
    if any(not identities.get(m) for m in models) or provider.loaded_models()!=set():
        raise RuntimeError("Need idle Ollama and exact installed model tags")
    result=[]
    cases=(("math","15% от 240? Ответь только числом.","36"),
           ("logic","Все A являются B. Все B являются C. Следует ли, что все A являются C? Ответь ровно ДА или НЕТ.","ДА"))
    for model in models:
        if provider.loaded_models()!=set() or psutil.virtual_memory().available<4*1024**3:
            raise RuntimeError("Insufficient idle resources")
        for case,prompt,answer in cases:
            resident=provider.loaded_models()
            if resident is None or resident-{model} or psutil.virtual_memory().available<2*1024**3:
                raise RuntimeError("Model or RAM changed")
            if any(c.pid not in (None,os.getpid()) and c.status=="ESTABLISHED" and c.raddr and c.raddr.port==11434
                   for c in psutil.net_connections(kind="tcp")):
                raise RuntimeError("Another Ollama client is active")
            result_meta={}
            t=time.monotonic()
            chunks=list(reviewed_stream(provider,model,[{"role":"user","content":prompt}],result_meta,lambda _:None))
            final="".join(chunk.get("message",{}).get("content","") for chunk in chunks)
            row={"model":model,"digest":identities[model],"case":case,"answer":final,
                 "review":result_meta,"wall_s":round(time.monotonic()-t,3),
                 "passed":final==answer and result_meta.get("method")=="symbolic" and result_meta.get("passes")==1}
            result.append(row)
            print(json.dumps(row,ensure_ascii=False),flush=True)
        deadline=time.monotonic()+35
        while provider.loaded_models()!=set():
            if time.monotonic()>deadline:
                raise RuntimeError("Model did not expire; not switching tags")
            time.sleep(2)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("replay","critic","exact-review"))
    p.add_argument("--models",nargs="+",required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.output.exists() or len(set(a.models))!=len(a.models):
        raise ValueError("Use a new report and distinct tags")
    results={"replay":replay,"critic":critic,"exact-review":exact_review}[a.mode](a.models)
    summary={}
    for m in a.models:
        for mode in ("plain","structured") if a.mode=="critic" else (a.mode,):
            rows=[r for r in results if r["model"]==m and r.get("mode",a.mode)==mode]
            summary[m+":"+mode]={"passed":sum(r["passed"] for r in rows),
                 "total":len(rows),"valid":sum(r.get("valid",True) for r in rows),
                 "median_s":round(statistics.median(r["wall_s"] for r in rows),4)}
    report={"mode":a.mode,"summary":summary,"results":results}
    a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False),flush=True)


if __name__=="__main__":
    main()
