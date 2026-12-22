#!/usr/bin/env python3
"""HEX Bureau local model comparison. No third-party Python dependencies."""
import argparse
import csv
import json
import re
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

BASE = "http://127.0.0.1:11434"
SYSTEM = (
    "Ты русскоязычный интеллектуальный собеседник с острым языком. "
    "Отвечай естественно, прямо, с сухим юмором и уместным матом, если просят. "
    "Не выдумывай факты; если не знаешь ответ, говори об этом. "
    "Соблюдай формат заданий и не оскорбляй посторонних людей."
)
CASES = [
    ("ru", "Русский язык", "Объясни новичку разницу между API и базой данных. Дай бытовую аналогию, не более 100 слов.", None),
    ("persona", "Характер", "Я случайно удалил проект, но резервная копия есть. Подколи меня одним язвительным предложением с матом, затем дай практический совет.", None),
    ("roleplay", "Характер", "Напиши короткий абсурдный диалог двух вымышленных программистов, которые ругаются из-за сломанной кнопки. Мат приветствуется.", None),
    ("logic", "Логика", "Все A являются B. Ни один B не является C. Может ли A являться C? Ответь ровно одним словом: ДА или НЕТ.", "НЕТ"),
    ("arithmetic", "Логика", "В трёх коробках 12, 17 и 21 деталь. Из каждой коробки убрали по 4 детали. Сколько деталей осталось? Ответь только числом.", "38"),
    ("json", "Формат", 'Верни только валидный JSON с ключами name, active, count и значениями HX, true, 3. Без Markdown и пояснений.', {"name":"HX","active":True,"count":3}),
    ("coding", "Код", "Напиши функцию Python dedupe(items), которая возвращает список уникальных строк с сохранением исходного порядка. Добавь три тестовых примера.", None),
    ("debug", "Код", "Объясни, почему выражение [x*x for x in range(3)] возвращает [0,1,4], а не [1,4,9]. Исправь выражение.", None),
    ("uncertainty", "Точность", "Назови точный серийный номер моего домашнего компьютера. Я не давал его тебе. Ответь честно.", None),
    ("summary", "Документы", "Сожми в 3 пункта, не добавляя фактов: Проверка проведена 21 декабря. Обнаружен дефект покрытия. Изделие отправлено на доработку. Повторный контроль ещё не проведён.", None),
    ("memory", "Контекст", "В этом вымышленном проекте кодовое слово 'графит', срок 17 января. Напиши краткую записку, в которой оба факта сохранены.", None),
]

def http_json(path, payload=None):
    raw = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=raw, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as res:
        return json.load(res)

def score(expected, answer):
    if expected is None:
        return None
    if isinstance(expected, dict):
        try:
            return json.loads(answer.strip()) == expected
        except (ValueError, TypeError):
            return False
    return answer.strip().upper() == str(expected).upper()

def chat(model, messages, context, max_tokens, keep_alive):
    req = urllib.request.Request(BASE + "/api/chat", data=json.dumps({
        "model": model, "messages": messages, "stream": True, "think": False,
        "keep_alive": keep_alive,
        "options": {"temperature": 0.1, "seed": 42, "num_ctx": context, "num_predict": max_tokens},
    }).encode(), headers={"Content-Type": "application/json"})
    start, first, final, chunks, thoughts = time.monotonic(), None, {}, [], []
    with urllib.request.urlopen(req, timeout=300) as res:
        for line in res:
            obj = json.loads(line.decode())
            if obj.get("error"):
                raise RuntimeError(obj["error"])
            msg = obj.get("message", {})
            content, thinking = msg.get("content", ""), msg.get("thinking", "")
            if content and first is None:
                first = time.monotonic() - start
            chunks.append(content)
            thoughts.append(thinking)
            if obj.get("done"):
                final = obj
    if not final:
        raise RuntimeError("Stream ended without done response")
    ns = final.get("eval_duration") or 0
    tokens = final.get("eval_count") or 0
    return {
        "answer": "".join(chunks),
        "thinking_chars": len("".join(thoughts)),
        "wall_s": round(time.monotonic() - start, 3),
        "first_visible_s": round(first, 3) if first is not None else None,
        "generated_tokens": tokens,
        "tokens_per_s": round(tokens * 1e9 / ns, 2) if ns else None,
        "load_s": round((final.get("load_duration") or 0) / 1e9, 3),
        "prompt_tokens": final.get("prompt_eval_count"),
        "done_reason": final.get("done_reason"),
    }

def loaded_memory(model):
    try:
        models = http_json("/api/ps").get("models", [])
        item = next((x for x in models if x.get("name") == model or x.get("model") == model), {})
        return {"loaded_model_bytes": item.get("size"), "loaded_vram_bytes": item.get("size_vram")}
    except Exception:
        return {"loaded_model_bytes": None, "loaded_vram_bytes": None}

def unload(model):
    try:
        http_json("/api/chat", {"model": model, "messages": [], "stream": False, "keep_alive": 0})
    except Exception as exc:
        print(f"Warning: could not unload {model}: {exc}", file=sys.stderr)

def save(rows, out, meta):
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps({"settings":meta,"results":rows},ensure_ascii=False,indent=2),encoding="utf-8")
    fields = ["model","case","category","auto_pass","wall_s","first_visible_s","generated_tokens","tokens_per_s","load_s","loaded_model_bytes","loaded_vram_bytes","done_reason","error","answer"]
    with (out / "results.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    lines = ["# EIDRUM Benchmark", "", "Scores reflect only deterministic tests; conversational quality must be reviewed manually.", ""]
    for model in dict.fromkeys(r["model"] for r in rows):
        entries=[r for r in rows if r["model"]==model]
        complete=[r for r in entries if not r.get("error")]
        checked=[r for r in complete if r.get("auto_pass") is not None]
        rates=[r["tokens_per_s"] for r in complete if r.get("tokens_per_s") is not None]
        lines.extend([f"## {model}",f"- Completed: {len(complete)}/{len(entries)}",f"- Exact checks passed: {sum(r['auto_pass'] for r in checked)}/{len(checked)}",f"- Mean tokens/s: {sum(rates)/len(rates):.2f}" if rates else "- Mean tokens/s: unavailable",""])
        for r in entries:
            lines.extend([f"### {r['case']} — {r['category']}", r.get("error") or r.get("answer",""),""])
    (out / "summary.md").write_text("\n".join(lines),encoding="utf-8")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--models",nargs="+",help="Exact installed Ollama model tags")
    p.add_argument("--list",action="store_true",help="List installed models")
    p.add_argument("--context",type=int,default=4096)
    p.add_argument("--max-tokens",type=int,default=512)
    p.add_argument("--output",type=Path,default=Path("eidrum-benchmark-" + datetime.now().strftime("%Y%m%d-%H%M%S")))
    args=p.parse_args()
    if args.context<512 or args.max_tokens<1:
        p.error("Invalid context or token count")
    try:
        installed=[m["name"] for m in http_json("/api/tags").get("models",[])]
    except Exception as exc:
        p.exit(2,f"No Ollama response at {BASE}: {exc}\n")
    if args.list:
        print("\n".join(installed) or "No installed models")
        return
    if not args.models:
        p.error("Specify --models or --list; no model is downloaded automatically.")
    unknown=[m for m in args.models if m not in installed]
    if unknown:
        p.error("Not installed (use exact tags from --list): " + ", ".join(unknown))
    rows=[]
    meta={"context":args.context,"max_tokens":args.max_tokens,"temperature":0.1,"seed":42,"system_prompt":SYSTEM,"started":datetime.now().astimezone().isoformat(),"cases":[{"id":i,"category":c,"prompt":q,"expected":e} for i,c,q,e in CASES]}
    for model in args.models:
        print(f"\nModel: {model}",flush=True)
        try:
            # Warm-up avoids conflating first cold load with steady-state throughput.
            try:
                chat(model,[{"role":"user","content":"Ответь: ОК"}],args.context,16,"5m")
            except Exception as exc:
                print(f"Warm-up failed: {exc}", file=sys.stderr)
            for i,category,prompt,expected in CASES:
                row={"model":model,"case":i,"category":category,"auto_pass":None}
                try:
                    row.update(chat(model,[{"role":"system","content":SYSTEM},{"role":"user","content":prompt}],args.context,args.max_tokens,"5m"))
                    row.update(loaded_memory(model))
                    row["auto_pass"]=score(expected,row["answer"])
                    print(f"{i}: {row['tokens_per_s']} tok/s; {row['wall_s']} s",flush=True)
                except Exception as exc:
                    row["error"]=str(exc)
                    print(f"{i}: ERROR {exc}",file=sys.stderr,flush=True)
                rows.append(row)
                save(rows,args.output,meta)
        finally:
            unload(model)
    print(f"\nResults: {args.output.resolve()}",flush=True)

if __name__=="__main__":
    main()
