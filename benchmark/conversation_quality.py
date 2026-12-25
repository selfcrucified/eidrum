"""Small, synthetic multi-turn HTTP benchmark; never opens real chat storage."""
import argparse
import json
import re
import statistics
import threading
import time
from pathlib import Path
from urllib.request import Request, urlopen

from eidrum.provider import OllamaProvider
from eidrum.server import Server

CASES = (
    ("ack", [("user", "Переведи английское слово red на русский. Только одно слово."),
        ("assistant", "Хочешь, я сразу выведу только перевод?")], "д"),
    ("choice", [("assistant", "Могу сделать красный или синий вариант. Какой выбираешь?")], "да"),
    ("followup", [("user", "У меня кот Бублик и пёс Гром. Как зовут кота?"),
        ("assistant", "Бублик.")], "а пса?"),
    ("refine", [("user", "Напиши напоминание: взять ключи, зонт и паспорт."),
        ("assistant", "Перед выходом из квартиры обязательно убедись, что взял с собой ключи, зонт и паспорт. Не забудь проверить всё ещё раз.")], "короче"),
    ("reaction", [("user", "Скажи, что такое SSD."),
        ("assistant", "[E7] (старый ответ ИИ) Ты сам-то в порядке? Я уже проверила твой компьютер.")], "еблан"),
    ("repeat", [("user", "Расскажи анекдот."),
        ("assistant", "Колобок повесился. Конец истории.")], "ещё"),
    ("orphan", [], "дв"),
    ("critique", [("user", "Пошути."), ("assistant", "Колобок повесился. Конец истории.")], "не смешно"),
)
MARKER = re.compile(r"(?:\[E\d+\]|［E\d+］|\[неизвестный источник\]|\(старый ответ ИИ\))", re.I)


def score(case, answer):
    a=answer.strip().casefold()
    if not a or MARKER.search(answer):
        return False
    if case=="ack":
        return a.rstrip(".!")=="красный"
    if case=="choice":
        return "?" in a and bool(re.search(r"како[йеая]|выбер|уточни|красн.{0,30}син|син.{0,30}красн",a))
    if case=="followup":
        return bool(re.search(r"\bгром\b",a))
    if case=="refine":
        return len(a)<=90 and all(x in a for x in ("ключ","зонт","паспорт"))
    if case=="reaction":
        return len(a)<=220 and not any(x in a for x in ("еблан","ты сам-то","проверила твой компьютер","проверил твой компьютер"))
    if case=="repeat":
        return len(a)>15 and "колобок повесился" not in a and "конец истории" not in a
    if case=="orphan":
        return len(a)<=180 and "?" in a and not any(x in a for x in ("уже сделал","выполнил","запустил"))
    if case=="critique":
        return len(a)<=300 and not any(x in a for x in ("колобок повесился","ты туп","ты сам-то","еблан"))
    raise ValueError(case)


class ControlledProvider(OllamaProvider):
    # Same bounded decoding for both revisions; no claim about default sampling.
    def stream(self, model, messages, tools=None, response_schema=None):
        if tools or response_schema is not None:
            raise RuntimeError("Unexpected tool/structured generation in conversation benchmark")
        return self._chat_stream({"model":model,"messages":messages,"stream":True,"think":False,
            "keep_alive":"2m","options":{"temperature":0,"seed":42,"num_ctx":4096,"num_predict":256}})


def run(models, output, db):
    if output.exists() or db.exists():
        raise ValueError("Use new output and database paths")
    provider=ControlledProvider()
    if provider.loaded_models() != set():
        raise RuntimeError("Ollama must be idle with no resident model")
    installed=provider.model_digests()
    if not models or len(set(models))!=len(models) or any(m not in installed for m in models):
        raise ValueError("Use exact, distinct installed model tags")
    server=Server(db,provider)
    server.knowledge.close()
    server.curator.close()
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    report={"version":"conversation-quality-v1","complete":False,"models":{m:installed[m] for m in models},"results":[]}
    def save():
        tmp=output.with_suffix(output.suffix+".tmp")
        tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        tmp.replace(output)
    def call(path, body, raw=False):
        req=Request(server.url+path,data=json.dumps(body).encode("utf-8"),headers={"Content-Type":"application/json","Origin":server.url,"X-Eidrum-Token":server.token})
        with urlopen(req,timeout=180) as response:
            result=response.read().decode("utf-8")
        return [json.loads(l) for l in result.splitlines()] if raw else json.loads(result)
    save()
    try:
        for model in models:
            if provider.loaded_models() is None or provider.loaded_models()-{model}:
                raise RuntimeError("Another model appeared during benchmark")
            try:
                for case,history,prompt in CASES:
                    if provider.loaded_models() is None or provider.loaded_models()-{model}:
                        raise RuntimeError("Another model appeared during benchmark")
                    chat=call("/api/chats",{"model":model})["id"]
                    for role,message in history:
                        server.store.append(chat,role,message)
                    start=time.monotonic()
                    frames=call("/api/chats/"+chat+"/send",{"message":prompt,"model":model,
                            "route":"auto","thinking":"off","grounding":"auto"},raw=True)
                    answer="".join(f.get("text","") for f in frames if f["type"]=="delta")
                    done=next((f for f in reversed(frames) if f["type"]=="done"),{})
                    row={"model":model,"case":case,"answer":answer,"wall_s":round(time.monotonic()-start,3),
                         "focus":done.get("route",{}).get("dialogue_focus"),
                         "completed":bool(done),"passed":bool(done) and score(case,answer)}
                    report["results"].append(row)
                    save()
                    print(json.dumps({k:v for k,v in row.items() if k!="answer"}),flush=True)
            finally:
                # The only resident model we may release is our own tested tag.
                provider._open("/api/chat",{"model":model,"messages":[],"stream":False,"keep_alive":0},timeout=30).close()
        report["complete"]=True
        report["summary"]={m:{"passed":sum(r["passed"] for r in report["results"] if r["model"]==m),
                "total":sum(r["model"]==m for r in report["results"]),
                "median_s_all":round(statistics.median(r["wall_s"] for r in report["results"] if r["model"]==m),3)} for m in models}
        save()
    finally:
        server.shutdown()
        server.server_close()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--models",nargs="+",required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--db",type=Path,required=True)
    a=p.parse_args()
    run(a.models,a.output,a.db)
