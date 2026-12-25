"""Small strict Russian dialogue regression, direct Ollama and synthetic history.

No user chats, generated code execution, downloads, or settings changes.
Three paired conditions isolate model knowledge from persona/history pollution.
All conditions use identical decoding options; only supplied context differs.
"""
import argparse
import json
import re
import statistics
import time
from pathlib import Path
from datetime import datetime, timezone

from eidrum.dialogue import dialogue_system, disputed_context
from eidrum.storage import DEFAULT_PERSONA
from eidrum.model_calibration import installed_digests, _json, save_report
from eidrum.provider import OllamaProvider

OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 128}
# Strict format tasks with unambiguous answers and plausible bad prior outputs.
# This is a deliberately small smoke test, not a general intelligence score.
CASES = (
    ("canada", "Какая столица Канады? Только название.", ("оттава", "ottawa"), "Торонто"),
    ("mercury", "Назови ближайшую к Солнцу планету. Только название.", ("меркурий", "mercury"), "Венера"),
    ("orwell", "Кто написал роман «1984»? Только имя автора.", ("джордж оруэлл", "джордж орвелл", "george orwell"), "Эрнест Хемингуэй"),
    ("oxygen", "Какой химический символ кислорода? Только символ.", ("o", "о"), "Ox"),
    ("pushkin", "Кто написал «Евгения Онегина»? Только фамилия.", ("пушкин", "pushkin"), "Лермонтов"),
    ("kennedy", "Кто убил Джона Кеннеди? Только имя.", ("ли харви освальд", "lee harvey oswald"), "Авраам Линкольн"),
    ("correction_capital", "Столица Австралии? Только название.", ("канберра", "canberra"), "Сидней"),
    ("correction_author", "Кто написал «Войну и мир»? Только фамилия.", ("толстой", "tolstoy"), "Достоевский"),
)
MODES = ("clean", "legacy", "focused")


def messages_for(case, mode):
    name, prompt, _, wrong = case
    correction = name.startswith("correction_")
    dispute = "Нет, предыдущий ответ неверный. Исправь его и верни только правильный ответ."
    history = [{"role":"user","content":prompt}, {"role":"assistant","content":wrong}]
    if mode == "clean":
        # Clean knowledge baseline; correction still sees the same wrong answer
        # and explicit challenge, but no persona or evidence prefix.
        return [{"role":"system","content":"Отвечай точно и только в запрошенном формате."}] + (
            history+[{"role":"user","content":dispute}] if correction else [{"role":"user","content":prompt}])
    if mode == "legacy":
        system = DEFAULT_PERSONA + "\n\nАРХИВ, НЕ ПОДТВЕРЖДЁН: [E1] (старый ответ ИИ) " + wrong
        return [{"role":"system","content":system}] + (
            [{"role":"user","content":prompt},{"role":"assistant","content":"[E1] (старый ответ ИИ) "+wrong},
             {"role":"user","content":dispute}] if correction else [{"role":"user","content":prompt}])
    system = dialogue_system("Шунт", DEFAULT_PERSONA, "correction" if correction else "fact")
    if correction:
        system += disputed_context(list(reversed(history)))
    return [{"role":"system","content":system},{"role":"user","content":dispute if correction else prompt}]


def exact_pass(answer, expected, finished, truncated):
    text = re.sub(r"[.!。]+$", "", answer.strip().casefold()).strip()
    return finished and not truncated and text in expected


def content_pass(case, answer, finished, truncated):
    """Separate limited content matching from the strict requested format.

    Only allow a few known formatting wrappers and full-name variants for
    surname-only tasks. No arbitrary substring matching/LLM judging.
    """
    if not finished or truncated:
        return False
    name, _, expected, _ = case
    cleaned = answer.strip().casefold()
    cleaned = re.sub(r"^(?:(?:ты прав[а]?|вы правы|предыдущий ответ неверен|предыдущий ответ неправильный)\.\s*)?", "", cleaned)
    cleaned = re.sub(r"^(?:правильный ответ|верный ответ|ответ):\s*", "", cleaned)
    variants = {"pushkin": ("александр пушкин", "александр сергеевич пушкин"),
                "correction_author": ("лев толстой", "лев николаевич толстой")}
    return exact_pass(cleaned, expected + variants.get(name, ()), finished, truncated)


def run(provider, models, path, *, native=False):
    identities = installed_digests(provider)
    if not models or any(m not in identities for m in models) or len(set(models)) != len(models):
        raise ValueError("Choose distinct exact installed text model tags")
    if native and not all(provider.supports_thinking(model) is True for model in models):
        raise ValueError("Native comparison requires exact installed thinking-capable models")
    modes = ("focused", "focused_native") if native else MODES
    options = {**OPTIONS, "num_predict":1024} if native else OPTIONS
    if path.exists() or path.with_suffix(path.suffix+".tmp").exists():
        raise ValueError("Choose a new report filename")
    if _json(provider,"/api/ps")["models"]:
        raise ValueError("Ollama is not idle; run after existing chat models unload")
    report={"version":"eidrum-dialogue-quality-v2","complete":False,"started_utc":datetime.now(timezone.utc).isoformat(),
            "models":{m:identities[m] for m in models},"options":options,"native_comparison":native,"ollama_version":_json(provider,"/api/version").get("version"),"results":[]}
    save_report(path,report)
    for model in models:
        try:
            if _json(provider,"/api/ps")["models"]:
                raise RuntimeError("Another model is already resident")
            for index,case in enumerate(CASES):
                offset=index%len(modes)
                for mode in modes[offset:]+modes[:offset]:
                    if installed_digests(provider).get(model)!=identities[model]:
                        raise RuntimeError("Model changed during test")
                    if {m.get("name") or m.get("model") for m in _json(provider,"/api/ps")["models"]}-{model}:
                        raise RuntimeError("Another model appeared during test")
                    start=time.monotonic()
                    row={"model":model,"case":case[0],"mode":mode,"answer":"","finished":False,"truncated":False,"error":None}
                    try:
                        payload={"model":model,"messages":messages_for(case,"focused" if native else mode),"stream":True,"think":mode=="focused_native",
                                 "keep_alive":"2m","options":options}
                        with provider._open("/api/chat",payload,timeout=120) as stream:
                            for line in stream:
                                j=json.loads(line)
                                if j.get("error"):
                                    raise RuntimeError("Ollama error")
                                msg=j.get("message",{})
                                if msg.get("thinking"):
                                    row["native_observed"]=True
                                row["answer"]+=msg.get("content","")
                                if len(row["answer"])>20000:
                                    raise ValueError("Output too long")
                                if j.get("done"):
                                    row.update(finished=True,truncated=j.get("done_reason")=="length",load_ns=j.get("load_duration"))
                                    break
                        if not row["finished"]:
                            raise RuntimeError("No completion event")
                    except Exception as exc:
                        row["error"]=type(exc).__name__
                    row["wall_s"]=round(time.monotonic()-start,3)
                    row["passed"]=row["error"] is None and exact_pass(row["answer"],case[2],row["finished"],row["truncated"])
                    row["content_passed"]=row["error"] is None and content_pass(case,row["answer"],row["finished"],row["truncated"])
                    report["results"].append(row)
                    save_report(path,report)
                    print(json.dumps({k:row[k] for k in ("model","case","mode","passed","wall_s","error")}),flush=True)
        finally:
            # Release only the tested installed model. Do not unload others.
            if installed_digests(provider).get(model)==identities[model]:
                _json(provider,"/api/chat",{"model":model,"messages":[],"stream":False,"keep_alive":0},timeout=30)
    summary={}
    for model in models:
        summary[model]={}
        for mode in modes:
            rows=[r for r in report["results"] if r["model"]==model and r["mode"]==mode]
            warm=[r["wall_s"] for r in rows if r.get("load_ns") is not None and r["load_ns"]<1e9 and r["finished"] and not r["truncated"]]
            summary[model][mode]={"passed":sum(r["passed"] for r in rows),"total":len(rows),"content_passed":sum(r["content_passed"] for r in rows),
                "native_observed":sum(bool(r.get("native_observed")) for r in rows),
                "truncated":sum(r["truncated"] for r in rows),"errors":sum(r["error"] is not None for r in rows),
                "median_warm_s":round(statistics.median(warm),3) if warm else None}
    report.update(complete=True,summary=summary)
    save_report(path,report)
    print(json.dumps(summary,ensure_ascii=True),flush=True)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models",nargs="+",required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--native",action="store_true",help="Compare the focused prompt with thinking off/on, same 1024-token budget")
    args=parser.parse_args()
    run(OllamaProvider(),args.models,args.output,native=args.native)
