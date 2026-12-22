"""Small reproducible retrieval fixture, independent of Ollama and GPU.

The expected IDs are labeled before querying. This measures retrieval only,
not whether a real language model subsequently answers correctly.
"""
import argparse
import json
import statistics
import tempfile
import time
from pathlib import Path

from eidrum.links import related_records, related_lines
from eidrum.recall import keywords
from eidrum.storage import Store


def run(noise=2048):
    with tempfile.TemporaryDirectory() as temp:
        store=Store(Path(temp)/"memory.sqlite")
        project=store.save_project("Benchmark")["id"]
        other=store.save_project("Excluded project")["id"]
        def chat(project_id=project,**kw):
            return store.create(project_id=project_id,**kw)
        def put(c,text,role="user"):
            return store.append(c["id"],role,text)
        # Interleaved irrelevant messages share common words, but do not
        # include the explicit identifiers used for the labeled paths.
        groups=[chat() for _ in range(16)]
        for i in range(noise):
            put(groups[i%len(groups)],f"Запись {i}: прошла обычная проверка, результат сохранён.")
        t=chat(); cases=[]
        a,b=chat(),chat()
        s=put(a,"Ремонт крыши: мастер Иван Петров отвечает за сроки.")
        e=put(b,"Иван Петров подтвердил доставку материала к пятнице.")
        put(chat(other),"Иван Петров PROJECT_HIDDEN.")
        cases.append(("cross-chat name","Когда ремонт крыши?",t,None,[],{s,e}))
        a,b=chat(),chat()
        s=put(a,"Проверить синхронизацию часов: какой узел её выполняет?")
        r=put(a,"Используем CLOCK_X47.","assistant")
        e=put(b,"CLOCK_X47 стабилен на новой прошивке.")
        cases.append(("adjacent answer","узел синхронизации часов",t,None,[],{s,r,e}))
        store.add_memory("Используем STORAGE_Z81",fact_key="диск резервной копии",project_id=project)
        e=put(chat(),"STORAGE_Z81 доступен после перезагрузки.")
        cases.append(("active fact","диск резервной копии",t,None,[],{e}))
        e=put(chat(),"Мария Волкова подтвердила дату 14 января.")
        recent_id=put(t,"Смену согласует Мария Волкова.")
        put(t,"Принято.","assistant")
        cases.append(("pronoun follow-up","А когда она освободится?",t,recent_id,store.recent_messages(t["id"]),{e}))
        # An unrelated negative query checks that no anchor is invented.
        cases.append(("negative","Вулканическая активность Исландии",t,None,[],set()))
        results=[]
        for name,prompt,target,before,recent,wanted in cases:
            terms=keywords(prompt)
            times=[]
            for _ in range(3):
                start=time.perf_counter()
                raw=store.recall_messages(target,terms,before_id=before)
                paths=related_records(store,target,prompt,terms,raw,before,recent)
                lines,refs=related_lines(paths)
                times.append((time.perf_counter()-start)*1000)
            baseline={r["id"] for r in raw}
            expanded=baseline|{r["message_id"] for r in refs}
            results.append({"case":name,"expected":len(wanted),
                            "raw_hits":len(wanted&baseline),"expanded_hits":len(wanted&expanded),
                            "raw_results":len(baseline),"expanded_results":len(expanded),
                            "link_chars":sum(len(line)+1 for line in lines),
                            "median_lookup_ms":round(statistics.median(times),2)})
        return {"noise_messages":noise,"labeled_targets":sum(x["expected"] for x in results),
                "raw_hits":sum(x["raw_hits"] for x in results),
                "expanded_hits":sum(x["expanded_hits"] for x in results),"cases":results}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--noise",type=int,default=2048)
    args=parser.parse_args()
    if not 0<=args.noise<=50000:
        parser.error("--noise must be between 0 and 50000")
    print(json.dumps(run(args.noise),ensure_ascii=False,indent=2))
