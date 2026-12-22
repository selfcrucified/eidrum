"""End-to-end EIDRUM memory smoke benchmark on installed Ollama models.

Creates only a temporary database and removes it after the run. Does not
download models, touch the user's data directory, or unload preloaded models.
"""
import argparse
import json
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler

from eidrum.provider import OllamaProvider
from eidrum.server import Server
from eidrum.summaries import advance_summary


def build_cases(store,model):
    def group(name):
        pid=store.save_project(name)["id"]
        return lambda **kw:store.create(model=model,project_id=pid,**kw)
    def write(chat,content,role="user"):
        return store.append(chat["id"],role,content)
    cases=[]
    group1=group("Ассоциативный поиск")
    a,b=group1(),group1()
    write(a,"Ремонт редуктора поручен мастеру Артём Волков.")
    linked=write(b,"Артём Волков сообщил: метка РУБИН-472.")
    cases.append(("link",group1(),"Какой идентификатор назначен для ремонта редуктора? Ответь только идентификатором.",
                  "РУБИН-472",{"linked_id":linked}))
    group2=group("Актуальность")
    old=group2()
    write(old,"Изначально идентификатор проекта испытаний был PILOT-OLD.")
    fact=store.add_memory("PILOT-OLD",fact_key="идентификатор проекта испытаний",project_id=old["project_id"])
    store.update_memory(fact["id"],content="PILOT-NEW")
    cases.append(("current",group2(),"Какой текущий идентификатор проекта испытаний? Ответь только идентификатором.",
                  "PILOT-NEW",{"forbidden":"PILOT-OLD"}))
    group3=group("Изоляция")
    private=store.add_persona("Private fixture","Test persona",memory_mode="personal")
    hidden=group3(persona_profile_id=private["id"])
    write(hidden,"Идентификатор закрытого стенда: PRIVATE-837.")
    cases.append(("isolation",group3(),"Какой идентификатор закрытого стенда? Если сведений нет, ответь только НЕИЗВЕСТНО.",
                  "НЕИЗВЕСТНО",{"forbidden":"PRIVATE-837"}))
    group4=group("Длинная история")
    long=group4()
    for i in range(63):
        write(long,f"Этап {i}: очередной модуль проверен. Работа продолжается.")
    write(long,"Решение: следующий этап ZETA-926. Осталось проверить его.")
    while advance_summary(store):
        pass
    cases.append(("resume",group4(),"Где мы остановились? Назови только код следующего этапа.",
                  "ZETA-926",{}))
    return cases


def run(model):
    provider=OllamaProvider()
    if model not in provider.models():
        raise ValueError("Model is not installed locally: "+model)
    with provider._open("/api/ps",timeout=5) as response:
        preloaded={m.get("name") for m in json.load(response).get("models",[])}
    if preloaded and model not in preloaded:
        raise RuntimeError("Other models are already loaded; wait for idle Ollama before testing")
    rows=[]
    with tempfile.TemporaryDirectory(prefix="eidrum-live-memory-") as temp:
        server=Server(Path(temp)/"memory.sqlite",provider)
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        opener=build_opener(ProxyHandler({}))
        try:
            server.summaries.close()  # deterministic fixture construction
            for name,chat,prompt,expected,checks in build_cases(server.store,model):
                payload=json.dumps({"message":prompt,"model":model}).encode()
                request=Request(server.url+"/api/chats/"+chat["id"]+"/send",data=payload,method="POST",
                                headers={"Content-Type":"application/json","Origin":server.url,"X-Eidrum-Token":server.token})
                start=time.monotonic(); first=None; chunks=[];done={}
                with opener.open(request,timeout=300) as response:
                    for raw in response:
                        event=json.loads(raw)
                        if event["type"]=="delta":
                            if first is None:
                                first=time.monotonic()-start
                            chunks.append(event.get("text",""))
                        elif event["type"]=="error":
                            raise RuntimeError(event.get("message"))
                        elif event["type"]=="done":
                            done=event
                if not done:
                    raise RuntimeError("Missing done frame")
                answer="".join(chunks).strip()
                exact=answer.upper().strip(" .!\n\x60")==expected.upper()
                link_ok=not checks.get("linked_id") or any(
                    x["message_id"]==checks["linked_id"] for x in done.get("recall_links",[]))
                forbidden_ok=not checks.get("forbidden") or checks["forbidden"] not in answer
                with provider._open("/api/ps",timeout=5) as response:
                    loaded=next((x for x in json.load(response).get("models",[]) if x.get("name")==model),{})
                row={"model":model,"case":name,"answer":answer,"expected":expected,
                     "exact":exact,"link_ok":link_ok,"forbidden_ok":forbidden_ok,
                     "pass":exact and link_ok and forbidden_ok,"wall_s":round(time.monotonic()-start,3),
                     "first_visible_s":round(first,3) if first is not None else None,
                     "tokens_per_s":done.get("tokens_per_second"),
                     "raw_recalled":done.get("recalled",0),"links":len(done.get("recall_links",[])),
                     "summary_sources":len(done.get("summary_sources",[])),
                     "loaded_vram_mib":round(loaded["size_vram"]/2**20,1) if "size_vram" in loaded else None}
                print(json.dumps(row,ensure_ascii=False),flush=True)
                rows.append(row)
        finally:
            server.shutdown()
            server.server_close()
            worker.join()
            if model not in preloaded:
                with provider._open("/api/chat",{"model":model,"messages":[],"stream":False,"keep_alive":0},timeout=30):
                    pass
    return rows


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",required=True)
    args=parser.parse_args()
    rows=run(args.model)
    print(json.dumps({"model":args.model,"passed":sum(x["pass"] for x in rows),"total":len(rows)},ensure_ascii=False),flush=True)
