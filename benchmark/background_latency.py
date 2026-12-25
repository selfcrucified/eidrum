"""Measure simulated foreground admission, without models or real chat data.

Run from repository root: python -m benchmark.background_latency
The uninterruptible control uses the same graph pipeline without IdlePolicy,
equivalent to the old worker holding the lock for a whole model response.
These measurements do not measure actual Ollama tokens/s or GPU allocations.
"""
import json
import statistics
import tempfile
import threading
import time
from pathlib import Path

from eidrum.background import BackgroundDeferred, IdlePolicy
from eidrum.knowledge import KnowledgeGraph, migrate_knowledge_schema
from eidrum.provider import ModelProvider
from eidrum.storage import Store


def measure(cooperative):
    active = set()
    started = threading.Event()
    lock = threading.Lock()
    class SlowProvider(ModelProvider):
        def models(self): return ["mock:8b"]
        def loaded_models(self): return {"mock:8b"}
        def stream(self, model, messages):
            for _ in range(20):
                time.sleep(.10)
                started.set()
                yield {"message":{"content":" "},"done":False}
            yield {"message":{"content":'{"relations":[]}'},"done":True}

    with tempfile.TemporaryDirectory() as temp:
        store = Store(Path(temp)/"memory.sqlite")
        with store.connect() as db: migrate_knowledge_schema(db)
        store.add_memory("Alice uses EIDRUM.")
        graph = KnowledgeGraph(store, SlowProvider(), lock, active, autostart=False,
                               policy=IdlePolicy(active, quiet_seconds=0, pressure=lambda: False))
        errors = []
        def worker():
            try:
                with lock:
                    graph.process_one(background=cooperative)
            except BackgroundDeferred:
                if not cooperative: errors.append("Unexpected interruption")
            except Exception as exc:
                errors.append(str(exc))
                started.set()
        thread = threading.Thread(target=worker)
        thread.start()
        if not started.wait(5):
            raise RuntimeError("Simulated model did not start")
        beginning = time.monotonic()
        active.add("foreground")
        with lock:
            delay = time.monotonic()-beginning
        thread.join(5)
        pending = graph.status()["pending"]
        graph.close()
        if errors or pending != int(cooperative):
            raise RuntimeError(f"Unexpected result: {errors}, pending={pending}")
        return round(delay*1000, 1)


def main():
    control = [measure(False) for _ in range(3)]
    cooperative = [measure(True) for _ in range(3)]
    print(json.dumps({"control_ms":control,"cooperative_ms":cooperative,
                      "median_control_ms":statistics.median(control),
                      "median_cooperative_ms":statistics.median(cooperative),
                      "measurement":"synthetic chunks, 100 ms interval, no real model"}))


if __name__ == "__main__":
    main()
