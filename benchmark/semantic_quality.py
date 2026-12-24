"""Small live-model quality check for EIDRUM's real semantic retrieval path."""
import argparse
import json
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

from eidrum.provider import OllamaProvider
from eidrum.semantic import SemanticMemory
from eidrum.storage import Store

CASES = [
    ("\u041a\u0430\u043a\u043e\u0439 \u043f\u0435\u0440\u0441\u043e\u043d\u0430\u0436 \u0438\u0441\u043f\u043e\u043b\u044c\u0437\u0443\u0435\u0442\u0441\u044f \u043f\u043e \u0443\u043c\u043e\u043b\u0447\u0430\u043d\u0438\u044e \u0432 \u043f\u0440\u0438\u043b\u043e\u0436\u0435\u043d\u0438\u0438?", "\u0428\u0443\u043d\u0442 \u044f\u0432\u043b\u044f\u0435\u0442\u0441\u044f \u0431\u0430\u0437\u043e\u0432\u044b\u043c \u043f\u0435\u0440\u0441\u043e\u043d\u0430\u0436\u0435\u043c EIDRUM."),
    ("\u041a\u0430\u043a\u043e\u0439 \u043a\u043e\u0434 \u0431\u044b\u043b \u0443 \u0440\u0435\u0437\u0435\u0440\u0432\u043d\u043e\u0433\u043e \u043c\u0430\u0440\u0448\u0440\u0443\u0442\u0430 \u043f\u043e\u0441\u043b\u0435 \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0438 \u043d\u0430\u043a\u043e\u043f\u0438\u0442\u0435\u043b\u044f?", "\u0420\u0435\u0437\u0435\u0440\u0432\u043d\u044b\u0439 \u043c\u0430\u0440\u0448\u0440\u0443\u0442 \u043f\u043e\u0441\u043b\u0435 \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0438 \u043d\u0430\u043a\u043e\u043f\u0438\u0442\u0435\u043b\u044f \u0438\u043c\u0435\u0435\u0442 \u043a\u043e\u0434 XENON-314."),
    ("\u041a\u0430\u043a \u043d\u0430\u0437\u044b\u0432\u0430\u0435\u0442\u0441\u044f \u0442\u0451\u043c\u043d\u0430\u044f \u0442\u0435\u043c\u0430 \u0438\u043d\u0442\u0435\u0440\u0444\u0435\u0439\u0441\u0430?", "\u0422\u0451\u043c\u043d\u0430\u044f \u0442\u0435\u043c\u0430 \u0438\u043d\u0442\u0435\u0440\u0444\u0435\u0439\u0441\u0430 \u043d\u0430\u0437\u044b\u0432\u0430\u0435\u0442\u0441\u044f HX Noire."),
    ("\u041a\u0430\u043a\u0430\u044f \u043b\u043e\u043a\u0430\u043b\u044c\u043d\u0430\u044f \u043c\u043e\u0434\u0435\u043b\u044c \u043f\u0440\u043e\u0448\u043b\u0430 \u0432\u0441\u0435 \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0438 \u043f\u0430\u043c\u044f\u0442\u0438?", "\u0412\u0441\u0435 \u043f\u044f\u0442\u044c \u043f\u0440\u043e\u0432\u0435\u0440\u043e\u043a \u043f\u0430\u043c\u044f\u0442\u0438 \u043f\u0440\u043e\u0448\u043b\u0430 \u043c\u043e\u0434\u0435\u043b\u044c Qwen3 Abliterated 8B."),
    ("\u041a\u0430\u043a \u0440\u0430\u0431\u043e\u0442\u0430\u0435\u0442 \u0430\u0441\u0441\u043e\u0446\u0438\u0430\u0442\u0438\u0432\u043d\u0430\u044f \u043f\u0430\u043c\u044f\u0442\u044c?", "\u0410\u0441\u0441\u043e\u0446\u0438\u0430\u0442\u0438\u0432\u043d\u0430\u044f \u043f\u0430\u043c\u044f\u0442\u044c \u0441\u0432\u044f\u0437\u044b\u0432\u0430\u0435\u0442 \u043d\u0430\u0439\u0434\u0435\u043d\u043d\u044b\u0435 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u044f, \u0441\u043e\u0441\u0435\u0434\u043d\u0438\u0435 \u043e\u0442\u0432\u0435\u0442\u044b \u0438 \u0441\u0432\u044f\u0437\u0430\u043d\u043d\u044b\u0435 \u043e\u0431\u0441\u0443\u0436\u0434\u0435\u043d\u0438\u044f \u043c\u0435\u0436\u0434\u0443 \u0447\u0430\u0442\u0430\u043c\u0438."),
    ("\u0413\u0434\u0435 \u0445\u0440\u0430\u043d\u0438\u0442\u0441\u044f \u043f\u043e\u043b\u043d\u0430\u044f \u0438\u0441\u0442\u043e\u0440\u0438\u044f \u0440\u0430\u0437\u0433\u043e\u0432\u043e\u0440\u043e\u0432?", "\u041f\u043e\u043b\u043d\u0430\u044f \u0438\u0441\u0442\u043e\u0440\u0438\u044f \u0440\u0430\u0437\u0433\u043e\u0432\u043e\u0440\u043e\u0432 \u0441\u043e\u0445\u0440\u0430\u043d\u044f\u0435\u0442\u0441\u044f \u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e \u0432 \u0431\u0430\u0437\u0435 SQLite."),
]
DECOYS = [
    "\u041f\u0440\u043e\u0435\u043a\u0442 EIDRUM \u0440\u0430\u0437\u0440\u0430\u0431\u043e\u0442\u0430\u043d \u0431\u044e\u0440\u043e HX Bureau.",
    "\u0418\u043d\u0442\u0435\u0440\u0444\u0435\u0439\u0441 \u043d\u0430\u043f\u0438\u0441\u0430\u043d \u043d\u0430 JavaScript \u0438 Python.",
    "\u0413\u0435\u043d\u0435\u0440\u0430\u0446\u0438\u044f \u0438\u0437\u043e\u0431\u0440\u0430\u0436\u0435\u043d\u0438\u0439 \u0432\u044b\u043f\u043e\u043b\u043d\u044f\u0435\u0442\u0441\u044f \u0447\u0435\u0440\u0435\u0437 ComfyUI.",
    "\u0414\u043b\u044f \u0443\u0441\u043a\u043e\u0440\u0435\u043d\u0438\u044f \u0438\u0441\u043f\u043e\u043b\u044c\u0437\u0443\u0435\u0442\u0441\u044f Flash Attention.",
    "\u041c\u043e\u0434\u0435\u043b\u044c Dolphin3 \u0438\u043c\u0435\u0435\u0442 \u0432\u043e\u0441\u0435\u043c\u044c \u043c\u0438\u043b\u043b\u0438\u0430\u0440\u0434\u043e\u0432 \u043f\u0430\u0440\u0430\u043c\u0435\u0442\u0440\u043e\u0432.",
    "\u041e\u043a\u043d\u043e \u043f\u0440\u0438\u043b\u043e\u0436\u0435\u043d\u0438\u044f \u043e\u0442\u043a\u0440\u044b\u0432\u0430\u0435\u0442\u0441\u044f \u0432 \u0431\u0440\u0430\u0443\u0437\u0435\u0440\u0435 \u0438\u043b\u0438 WebView.",
]

# Values deliberately lack the query vocabulary. Assess the saved-fact path,
# rather than asking the chat model to hallucinate or repeat fixture values.
FACT_CASES = [
    ("Как зовут моего домашнего зверя?", "Личное", "имя кошки", "Марта"),
    ("Какой индекс запасного пути после диагностики SSD?", "Испытания", "код резервного маршрута после проверки накопителя", "XENON-314"),
    ("Как называется оформление приложения в тёмных тонах?", "Интерфейс", "название тёмной цветовой темы", "Lumen Dark"),
    ("На чём я езжу на двух колёсах?", "Транспорт", "модель мотоцикла", "Vortex M2"),
    ("Какая машина для локальных вычислений у меня дома?", "Оборудование", "имя домашнего компьютера", "Rig-9"),
    ("Какого числа нужно поздравить меня с днём рождения?", "Личное", "дата рождения", "17.07"),
]
FACT_DECOYS = [
    ("Личное", "название любимого фильма", "Сталкер"),
    ("Испытания", "идентификатор основной ветки", "ALPHA-42"),
    ("Интерфейс", "цвет акцента", "Красный"),
    ("Транспорт", "модель автомобиля", "Nova City"),
    ("Оборудование", "название видеокарты", "Arc A750"),
    ("Личное", "дата начала отпуска", "10.06"),
]


def run(model, noise=2048):
    started = time.perf_counter()
    provider = OllamaProvider()
    temp = tempfile.TemporaryDirectory(prefix="eidrum-semantic-quality-")
    store = Store(Path(temp.name) / "memory.sqlite")
    source = store.create()
    expected = [answer for _, answer in CASES]
    for passage in expected + DECOYS:
        store.append(source["id"], "user", passage)
    for i in range(noise):
        store.append(source["id"], "user",
                     f"Routine archive note {i}: standard maintenance check, status review, and ordinary project update.")
    fact_ids = [store.add_memory(value, category, fact_key=key)["id"]
                for _, category, key, value in FACT_CASES]
    for category, key, value in FACT_DECOYS:
        store.add_memory(value, category, fact_key=key)
    index = SemanticMemory(store, provider, threading.Lock(), autostart=False)
    try:
        index.configure(model)
        with patch("eidrum.semantic.ram_pressure", return_value=False):
            batches = 0
            while index.index_batch():
                batches += 1
            target = store.create()
            results = []
            for question, answer in CASES:
                rows, _ = index.search(target, question, None, limit=1)
                found = rows[0]["content"] if rows else ""
                results.append({"expected": answer, "found": found, "pass": found == answer})
            fact_results = []
            for (question, _, key, value), expected_id in zip(FACT_CASES, fact_ids):
                start = time.perf_counter()
                _, facts = index.search(target, question, None, limit=1)
                ranked_ids = list(facts)
                rank = ranked_ids.index(expected_id) + 1 if expected_id in ranked_ids else None
                fact_results.append({"query": question, "key": key, "expected": value,
                                     "rank": rank, "score": facts.get(expected_id),
                                     "query_ms": round((time.perf_counter()-start)*1000, 2)})
        status = index.status()
        return {"model": model, "documents": len(expected) + len(DECOYS) + noise,
                "noise_documents": noise, "queries": len(CASES), "batches": batches,
                "indexed": status["indexed"],
                "recall_at_1": sum(item["pass"] for item in results),
                "fact_queries": len(FACT_CASES),
                "fact_sources": len(FACT_CASES) + len(FACT_DECOYS),
                "fact_recall_at_1": sum(item["rank"] == 1 for item in fact_results),
                "fact_recall_at_3": sum(item["rank"] is not None and item["rank"] <= 3 for item in fact_results),
                "fact_results": fact_results,
                "elapsed_s": round(time.perf_counter() - started, 2),
                "results": results}
    finally:
        index.close()
        temp.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="embeddinggemma:latest")
    parser.add_argument("--noise", type=int, default=2048)
    args = parser.parse_args()
    if not 0 <= args.noise <= 10000:
        parser.error("--noise must be between 0 and 10000")
    result = run(args.model, args.noise)
    print(json.dumps(result, ensure_ascii=True, indent=2))
    raise SystemExit(0 if result["recall_at_1"] == result["queries"]
                     and result["fact_recall_at_3"] == result["fact_queries"] else 1)
