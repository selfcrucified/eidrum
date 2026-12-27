"""Paired CPU proof coverage and optional local-model baseline.

Same synthetic requests on both revisions. 'proved' requires correct output,
the expected symbolic rule, a proof tool result and zero model invocations.
It measures application logic, not the intelligence of an uncalled model.
"""
import argparse
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from urllib.request import Request, urlopen

from eidrum.provider import ModelProvider, OllamaProvider
from eidrum.server import Server

CONFLICT="Условия противоречат друг другу."
CASES=(
    ("chain","Если A, B. Если B, C. A. Следует ли из этого обязательно, что C?","ДА","implication"),
    ("contraposition","Если A, B. Не B. Следует ли из этого обязательно, что не A?","ДА","implication"),
    ("negative_rule","Если не A, B. Не A. Следует ли из этого обязательно, что B?","ДА","implication"),
    ("unrelated_atom","Если A, B. C. Следует ли из этого обязательно, что A?","НЕТ","implication"),
    ("both_required","Если A и B, C. A. Не B. Следует ли из этого обязательно, что C?","НЕТ","implication"),
    ("inclusive_or","A или B (или оба). Не A. Следует ли из этого обязательно, что B?","ДА","implication"),
    ("impossible_conclusion","Если A, B. Не B. Возможно ли, что A?","НЕТ","propositional_possibility"),
    ("possible_conclusion","Если A, B. B. Возможно ли, что не A?","ДА","propositional_possibility"),
    ("inconsistent_no_explosion","Если A, B. A. Не B. Следует ли из этого обязательно, что C?",CONFLICT,"implication"),
    ("inconsistent_check","Если A, B. A. Не B. Совместимы ли условия?","НЕТ","propositional_consistency"),
    ("natural_negation","Если насос исправен, индикатор горит. Неверно, что индикатор горит. Следует ли из этого обязательно, что неверно, что насос исправен?","ДА","implication"),
    ("class_empty","Все A являются B. Следует ли, что существует A?","НЕТ","class_existence"),
    ("class_exists","Все A являются B. Существует A. Следует ли, что некоторые A являются B?","ДА","class_existential"),
    ("class_exclusion","Все A являются B. Ни один B не является C. Следует ли, что ни один A не является C?","ДА","class_exclusion"),
    ("class_empty_compatible","Все A являются B. Ни один A не является B. Совместимы ли условия?","ДА","class_consistency"),
    ("class_nonempty_conflict","Все A являются B. Ни один A не является B. Существует A. Совместимы ли условия?","НЕТ","class_consistency"),
    ("class_distinct_witnesses","Некоторые A являются B. Некоторые A не являются B. Совместимы ли условия?","ДА","class_consistency"),
    ("class_negative_exists","Некоторые A являются B. Ни один B не является C. Следует ли, что некоторые A не являются C?","ДА","class_existential"),
    ("legacy_inverse","Если A, B. B. Следует ли из этого обязательно, что A?","НЕТ","implication"),
    ("legacy_class","Все A являются B. Ни один B не является C. Может ли A являться C?","НЕТ","class_possibility"),
)
CONTROLS=(
    ("ambiguous_or","A или B. A. Следует ли из этого обязательно, что B?"),
    ("ordinary_fact","Какая столица Канады? Только название."),
)

class Sentinel(ModelProvider):
    def __init__(self,models):self.tags=models;self.calls=0
    def models(self):return self.tags
    def stream(self,model,messages):
        self.calls+=1
        yield {"message":{"content":"INFERENCE_REQUIRED"},"done":True}

class Live(OllamaProvider):
    def __init__(self):super().__init__(keep_alive="20s");self.calls=0
    def _chat_stream(self,payload):
        import psutil
        model=payload["model"]
        resident=self.loaded_models()
        if resident is None or resident-{model} or psutil.virtual_memory().available<2*1024**3:
            raise RuntimeError("Resource guard")
        if any(c.pid not in (None,os.getpid()) and c.status=="ESTABLISHED" and c.raddr and c.raddr.port==11434
               for c in psutil.net_connections(kind="tcp")):
            raise RuntimeError("Another Ollama client")
        self.calls+=1
        yield from super()._chat_stream(payload)

def run(models,live=False,verbose=False):
    provider=Live() if live else Sentinel(models)
    results=[]
    for model in models:
        if live:
            import psutil
            if model not in provider.model_digests() or provider.loaded_models()!=set() or psutil.virtual_memory().available<4*1024**3:
                raise RuntimeError("Exact installed model, idle Ollama and 4 GiB available RAM required")
        with tempfile.TemporaryDirectory(prefix="eidrum-premise-") as tmp:
            server=Server(Path(tmp)/"chat.sqlite3",provider,background_workers=False)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def call(path,body=None):
                req=Request(server.url+path,data=None if body is None else json.dumps(body).encode("utf-8"),
                            headers={"Content-Type":"application/json","Origin":server.url,"X-Eidrum-Token":server.token})
                with urlopen(req,timeout=120) as a:reply=a.read().decode("utf-8")
                return [json.loads(line) for line in reply.splitlines()] if path.endswith("/send") else json.loads(reply)
            try:
                for name,prompt,answer,rule in (*CASES,*((n,p,None,None) for n,p in CONTROLS)):
                    chat=call("/api/chats",{"model":model})["id"]
                    # An unrelated prior assistant answer must not bias proof.
                    server.store.append(chat,"assistant","Предыдущий ответ ИИ: ДА, все условия верны.")
                    before=provider.calls;start=time.monotonic()
                    frames=call("/api/chats/"+chat+"/send",{"message":prompt,"model":model,"route":"auto",
                                                           "thinking":"off","review":"off","grounding":"auto"})
                    output="".join(f.get("text","") for f in frames if f["type"]=="delta")
                    done=next((x for x in reversed(frames) if x["type"]=="done"),{})
                    tool=next((x["result"] for x in frames if x["type"]=="tool" and x["name"]=="solve_symbolic"),{})
                    route=done.get("route",{});calls=provider.calls-before
                    saved=server.store.get(chat)["messages"]
                    raw_saved=next((m["content"] for m in reversed(saved) if m["role"]=="user"),None)==prompt
                    exact=output.strip().casefold()==answer.casefold() if answer else None
                    proof=bool(done and exact and route.get("kind")=="reasoning" and tool.get("rule")==rule
                               and tool.get("steps") and calls==0 and raw_saved)
                    persisted=bool(tool and saved[-1].get("routing_result",{}).get("logic_proof",{}).get("steps")==tool.get("steps"))
                    row={"model":model,"case":name,"answer":output[:240],"exact":exact,"proved":proof,
                         "control":rule is None,"fallback":rule is None and calls==1 and not tool and bool(done),
                         "calls":calls,"proof_persisted":persisted,"wall_s":round(time.monotonic()-start,4)}
                    results.append(row)
                    if verbose:print(json.dumps(row,ensure_ascii=True),flush=True)
            finally:server.shutdown();server.server_close();thread.join(3)
        if live and model!=models[-1]:time.sleep(24)
    return results

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--models",nargs="+",default=["mock:8b"])
    p.add_argument("--live",action="store_true")
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise ValueError("New report filename required")
    r=run(a.models,a.live,verbose=True)
    a.output.write_text(json.dumps({"complete":True,"live":a.live,"results":r},ensure_ascii=False,indent=2),encoding="utf-8")
