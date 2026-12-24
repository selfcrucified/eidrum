"""Direct-model role calibration from fixed synthetic, strictly scored tasks.

No chat history, external endpoints, model downloads, or generated-code execution.
The report supports cautious recommendations, not automatic changes to settings.
"""
import argparse
import hashlib
import json
import math
import platform
import re
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from .provider import OllamaProvider
from .model_routing import is_vision

VERSION = "eidrum-role-calibration-v1"
SYSTEM = "Отвечай точно, только в требуемом формате. Не добавляй пояснения, если они не запрошены."
OPTIONS = {"num_ctx": 4096, "num_predict": 128, "temperature": 0, "seed": 42}
CASES = (
    ("greeting", "fast", "На приветствие ответь ровно: Привет!", "Привет!"),
    ("thanks", "fast", "Ответь на благодарность ровно двумя словами: Всегда пожалуйста", "Всегда пожалуйста"),
    ("short_format", "fast", "Я попросил короткое подтверждение. Верни только слово ГОТОВО.", "ГОТОВО"),
    ("short_language", "fast", "Переведи английское слово yes на русский. Ответь одним словом в нижнем регистре.", "да"),
    ("alias", "code", "Python 3: a=[1,2]; b=a; b.append(3); a=a+[4]; print(len(b)). Только число.", "3"),
    ("slice", "code", "Python 3: print(sum([4,7,2,9,5][1::2])). Только число.", "16"),
    ("closure", "code", "Python 3: funcs=[lambda: i for i in range(3)]; print(funcs[0]()). Только число.", "2"),
    ("javascript", "code", "JavaScript: console.log([1,2,3].map(x=>x*2).filter(x=>x>2).length). Только число.", "2"),
    ("sql_null", "code", "SQL: таблица t имеет три строки v: 4, NULL, 7. Что вернёт SELECT COUNT(v) FROM t? Только число.", "2"),
    ("bug_fix", "code", "Python: нужно получить независимый поверхностный список b из списка a. A: b=a; B: b=a.copy(). Выбери только A или B.", "B"),
    ("sets", "deep", "Все A являются B. Ни один B не является C. Может ли A быть C? Только ДА или НЕТ.", "НЕТ"),
    ("order", "deep", "В очереди Лена перед Максом; Дима после Оли; Оля перед Леной; Макс перед Димой; Ира после Димы. Кто в середине? Только имя.", "Макс"),
    ("conditional", "deep", "Если клапан открыт, индикатор горит. Индикатор горит. Следует ли обязательно, что клапан открыт? Только ДА или НЕТ.", "НЕТ"),
    ("percent", "deep", "480 увеличили на 15 процентов, затем уменьшили на 25 процентов. Итог? Только число.", "414"),
    ("independent", "deep", "Из 240 деталей 15 процентов отбракованы; затем 6 из отбракованных вернули в годные. Сколько годных? Только число.", "210"),
    ("deduction", "deep", "Есть ровно три ключа A, B, C. Один открывает дверь. A не открывает, B не открывает. Какой открывает? Только буква A, B или C.", "C"),
)
ROLE_CASES = {role: tuple(c for c in CASES if c[1] == role) for role in ("fast", "code", "deep")}
FINGERPRINT = hashlib.sha256(json.dumps([SYSTEM, OPTIONS, CASES], ensure_ascii=False,
                                        sort_keys=True, separators=(",", ":")).encode()).hexdigest()
MAX_MODELS = 8
MAX_REPORT_CHARS = 2_000_000


def host_key():
    # A local-host hint for latency comparisons, not a hardware attestation.
    return hashlib.sha256("|".join((platform.node(), platform.system(), platform.machine())).encode()).hexdigest()


def digest(value):
    return isinstance(value, str) and bool(re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", value))


def passed(row, expected):
    if (row.get("error") is not None or row.get("finished") is not True or row.get("truncated") is not False
            or not isinstance(row.get("answer"), str)):
        return False
    answer = row["answer"].strip()
    # Fast fixtures explicitly specify literal formatting; code/deep answer
    # tokens need not match capitalization if the prompt did not require it.
    literal = row.get("case") in {case[0] for case in ROLE_CASES["fast"]}
    return answer == expected if literal else answer.casefold() == expected.casefold()


def number(value, *, optional=False, maximum=1e12):
    return ((optional and value is None) or (type(value) in (float, int)
            and 0 <= value <= maximum and math.isfinite(value)))


def validate_report(report):
    """Strict shape, coverage and fixture identity; never trust supplied scores."""
    if (not isinstance(report, dict) or report.get("version") != VERSION
            or report.get("fingerprint") != FINGERPRINT or report.get("options") != OPTIONS
            or report.get("complete") is not True or report.get("system") != SYSTEM):
        raise ValueError("Нужен завершённый отчёт актуального бенчмарка ролей")
    models, rows = report.get("models"), report.get("results")
    if not isinstance(models, dict) or not 2 <= len(models) <= MAX_MODELS or not isinstance(rows, list):
        raise ValueError("Нужно сравнение минимум двух моделей")
    if not isinstance(report.get("host_key"), str) or not digest(report["host_key"]):
        raise ValueError("В отчёте отсутствует идентификатор тестового устройства")
    for tag, meta in models.items():
        if (not isinstance(tag, str) or not 1 <= len(tag) <= 200 or is_vision(tag)
                or not isinstance(meta, dict) or not digest(meta.get("digest"))):
            raise ValueError("Некорректные данные модели в отчёте")
    known = {case[0] for case in CASES}
    expected = {(tag, case) for tag in models for case in known}
    indexed = {}
    if len(rows) != len(expected):
        raise ValueError("Отчёт не содержит всех испытаний")
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("model"), str) or not isinstance(row.get("case"), str):
            raise ValueError("Некорректная запись испытания")
        key = (row["model"], row["case"])
        if key not in expected or key in indexed:
            raise ValueError("Лишнее или повторное испытание")
        if (not isinstance(row.get("answer"), str) or len(row["answer"]) > 20000
                or type(row.get("finished")) is not bool or type(row.get("truncated")) is not bool
                or (row.get("error") is not None and not isinstance(row["error"], str))
                or not all(number(row.get(field), optional=True) for field in ("wall_s","first_s","load_ns","vram_mib"))):
            raise ValueError("Некорректные метрики испытания")
        if row.get("wall_s") is None or (row.get("first_s") is not None and row["first_s"] > row["wall_s"]):
            raise ValueError("Некорректная длительность испытания")
        indexed[key] = row
    if indexed.keys() != expected:
        raise ValueError("Пропущены испытания")
    return models, indexed


def recommend(report, installed, *, local_host=None):
    """Return evidence-backed suggestions. Installed tag AND digest must match.

    A single correct-answer difference is a provisional quality lead; latency
    only breaks ties on the same host with at least three warm correct samples.
    A near tie is deliberately left unassigned. No trust in report summaries.
    """
    models, indexed = validate_report(report)
    eligible = sorted(tag for tag, data in models.items() if installed.get(tag) == data["digest"])
    excluded = sorted(set(models) - set(eligible))
    same_host = report["host_key"] == (local_host or host_key())
    suggestions, evidence = {}, {}
    for role, cases in ROLE_CASES.items():
        stats = []
        for tag in eligible:
            rows = [(indexed[tag, case[0]], case[3]) for case in cases]
            correct = [row for row, expected in rows if passed(row, expected)]
            warm = [row["wall_s"] for row in correct if row.get("load_ns") is not None
                    and row["load_ns"] < 1e9 and row.get("wall_s") is not None]
            vram = [row["vram_mib"] for row, _ in rows if row.get("vram_mib") is not None]
            stats.append({"model": tag, "passed": len(correct), "total": len(cases),
                          "warm_samples": len(warm), "median_warm_s": round(statistics.median(warm), 4) if warm else None,
                          "observed_vram_mib": round(max(vram), 1) if vram else None})
        stats.sort(key=lambda item: (-item["passed"], item["model"]))
        evidence[role] = stats
        winner, reason = None, "insufficient_comparison"
        if len(stats) >= 2:
            best = stats[0]["passed"]
            minimum = len(cases) if role == "fast" else math.ceil(len(cases)*.8)
            leaders = [item for item in stats if item["passed"] == best]
            if best < minimum:
                reason = "quality_below_threshold"
            elif len(leaders) == 1:
                winner, reason = leaders[0]["model"], "quality_lead"
            elif same_host and all(item["warm_samples"] >= 3 for item in leaders):
                speed = sorted(leaders, key=lambda item: item["median_warm_s"])
                first, second = speed[0]["median_warm_s"], speed[1]["median_warm_s"]
                if second - first >= .1 and first <= .85*second:
                    winner, reason = speed[0]["model"], "warm_latency_lead"
                else:
                    reason = "near_tie"
            else:
                reason = "latency_not_comparable"
        suggestions[role] = {"model": winner, "reason": reason}
    return {"suggestions": suggestions, "evidence": evidence, "excluded": excluded, "same_host": same_host}


def _json(provider, path, payload=None, timeout=5):
    with provider._open(path, payload, timeout=timeout) as response:
        return json.load(response)


def installed_digests(provider):
    """Only exact installed, non-embedding, non-vision tags with known digest."""
    return {tag: identity for tag, identity in provider.model_digests().items()
            if not is_vision(tag) and digest(identity)}


def measure(provider, model, case):
    name, _, prompt, _ = case
    row = {"model": model, "case": name, "answer": "", "finished": False, "truncated": False,
           "error": None, "wall_s": None, "first_s": None, "load_ns": None, "vram_mib": None}
    start = time.monotonic()
    try:
        payload = {"model": model, "messages": [{"role":"system","content":SYSTEM},{"role":"user","content":prompt}],
                   "stream": True, "think": False, "keep_alive": "2m", "options": OPTIONS}
        with provider._open("/api/chat", payload, timeout=120) as response:
            for line in response:
                if not line.strip():
                    continue
                event = json.loads(line)
                if event.get("error"):
                    raise RuntimeError(str(event["error"]))
                content = event.get("message",{}).get("content", "")
                if content:
                    if row["first_s"] is None:
                        row["first_s"] = time.monotonic() - start
                    row["answer"] += content
                    if len(row["answer"]) > 20000:
                        raise RuntimeError("Answer exceeds calibration limit")
                if event.get("done"):
                    row.update(finished=True, truncated=event.get("done_reason") == "length", load_ns=event.get("load_duration"))
                    break
        if not row["finished"]:
            raise RuntimeError("No completion event")
    except Exception as exc:
        row["error"] = str(exc)[:1000]
    row["wall_s"] = time.monotonic() - start
    try:
        loaded = _json(provider,"/api/ps")["models"]
        resident = [entry["size_vram"]/(1024**2) for entry in loaded if (entry.get("name") or entry.get("model")) == model
                    and number(entry.get("size_vram"),maximum=1e15)]
        if resident:
            row["vram_mib"] = max(resident)
    except Exception:
        pass
    return row


def save_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_suffix(path.suffix + ".tmp")
    stage.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    stage.replace(path)


def run(provider, models, path):
    models = list(dict.fromkeys(models))
    tags = installed_digests(provider)
    if not 2 <= len(models) <= MAX_MODELS or any(model not in tags for model in models):
        raise ValueError("Choose two to eight exact installed text model tags with known digests")
    if path.exists() or path.with_suffix(path.suffix+".tmp").exists():
        raise ValueError("Choose a new report filename")
    if _json(provider,"/api/ps")["models"]:
        raise ValueError("Ollama already has a model loaded; wait until idle")
    report = {"version":VERSION,"fingerprint":FINGERPRINT,"options":OPTIONS,"system":SYSTEM,"complete":False,
              "host_key":host_key(),"platform":platform.platform(),"started_utc":datetime.now(timezone.utc).isoformat(),
              "ollama_version": _json(provider,"/api/version").get("version"),
              "models":{tag:{"digest":tags[tag]} for tag in models},"results":[]}
    save_report(path,report)
    for model in models:
        if _json(provider,"/api/ps")["models"]:
            raise RuntimeError("Another Ollama model is loaded; stopping calibration")
        if installed_digests(provider).get(model) != tags[model]:
            raise RuntimeError("Model identity changed during calibration")
        try:
            for case in CASES:
                row=measure(provider,model,case)
                report["results"].append(row)
                save_report(path,report)
                print(json.dumps({"model":model,"case":case[0],"pass":passed(row,case[3]),
                                  "wall_s":round(row["wall_s"],3),"error":row["error"]},ensure_ascii=True),flush=True)
                # Stop instead of competing with an unrelated client/model.
                live = {item.get("name") or item.get("model") for item in _json(provider,"/api/ps")["models"]}
                if live - {model}:
                    raise RuntimeError("Another model appeared during calibration; stopping")
        finally:
            # This model was not resident before its benchmark. Never unload
            # a different or pre-existing model.
            if installed_digests(provider).get(model) == tags[model]:
                _json(provider,"/api/chat",{"model":model,"messages":[],"stream":False,"keep_alive":0},timeout=30)
    if any(installed_digests(provider).get(model) != tags[model] for model in models):
        raise RuntimeError("Model tags changed during calibration")
    report["complete"] = True
    save_report(path,report)
    print(json.dumps({"report":str(path.resolve()), **recommend(report,tags)},ensure_ascii=True),flush=True)
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models",nargs="+",required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args(argv)
    try:
        run(OllamaProvider(),args.models,args.output)
    except (ValueError,RuntimeError) as exc:
        parser.exit(1,str(exc)+"\n")


if __name__ == "__main__":
    main()
