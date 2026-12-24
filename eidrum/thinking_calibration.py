"""Paired direct-Ollama comparison of native thinking on and off.

Synthetic code/logic tasks only, no user history, downloads, generated-code
execution, or private thinking transcript. Run while Ollama is idle.
"""
import argparse
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from .model_calibration import (CASES, FINGERPRINT, OPTIONS, SYSTEM, _json,
                                installed_digests, passed, save_report)
from .provider import OllamaProvider
from .thinking import AUTO_BUDGET

VERSION = "eidrum-thinking-calibration-v1"
TEST_CASES = tuple(case for case in CASES if case[1] in {"code", "deep"})
TEST_OPTIONS = {**OPTIONS, "num_predict": AUTO_BUDGET}


def probe(provider, model, case, enabled):
    name, role, prompt, expected = case
    row = {"model": model, "case": name, "role": role, "think": enabled,
           "answer": "", "thinking_chars": 0, "wall_s": None, "first_s": None,
           "load_ns": None, "eval_count": None, "finished": False, "truncated": False, "error": None}
    start = time.monotonic()
    try:
        payload = {"model": model, "messages": [{"role": "system", "content": SYSTEM},
                                               {"role": "user", "content": prompt}],
                   "stream": True, "think": enabled, "options": TEST_OPTIONS, "keep_alive": "2m"}
        with provider._open("/api/chat", payload, timeout=180) as response:
            for line in response:
                if not line.strip():
                    continue
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise RuntimeError("Ollama returned an error")
                msg = chunk.get("message", {})
                # Count native thinking text, do not retain it in the report.
                row["thinking_chars"] += len(msg.get("thinking", ""))
                content = msg.get("content", "")
                if content:
                    if row["first_s"] is None and content.strip():
                        row["first_s"] = time.monotonic() - start
                    row["answer"] += content
                    if len(row["answer"]) > 20000:
                        raise ValueError("Answer exceeded report limit")
                if chunk.get("done"):
                    row.update(finished=True, truncated=chunk.get("done_reason") == "length",
                               eval_count=chunk.get("eval_count"), load_ns=chunk.get("load_duration"))
                    break
        if not row["finished"]:
            raise RuntimeError("No completion event")
    except Exception as exc:
        # Keep error class, never raw model thinking or request text.
        row["error"] = type(exc).__name__
    row["wall_s"] = time.monotonic() - start
    row["passed"] = passed(row, expected)
    return row


def summarize(rows):
    results = {}
    for enabled in (False, True):
        group = [r for r in rows if r["think"] is enabled]
        warm = [r["wall_s"] for r in group if type(r["load_ns"]) in (int, float)
                and 0 <= r["load_ns"] < 1e9 and r["finished"] and not r["error"]]
        results["on" if enabled else "off"] = {
            "total": len(group), "passed": sum(r["passed"] for r in group),
            "roles": {role: {"passed": sum(r["passed"] for r in group if r["role"] == role),
                            "total": sum(r["role"] == role for r in group)} for role in ("code", "deep")},
            "observed_thinking": sum(r["thinking_chars"] > 0 for r in group),
            "truncated": sum(r["truncated"] for r in group),
            "errors": sum(r["error"] is not None for r in group),
            "warm_samples": len(warm), "median_warm_s": round(statistics.median(warm), 3) if warm else None,
        }
    return results


def run(provider, model, path):
    identity = installed_digests(provider).get(model)
    if not identity:
        raise ValueError("Choose an exact installed text model tag with known digest")
    if provider.supports_thinking(model) is not True:
        raise ValueError("Model does not advertise native thinking support")
    if path.exists() or path.with_suffix(path.suffix + ".tmp").exists():
        raise ValueError("Choose a new report filename")
    if _json(provider, "/api/ps")["models"]:
        raise ValueError("Ollama already has a model loaded; wait until idle")
    report = {"version": VERSION, "fixture_fingerprint": FINGERPRINT, "complete": False,
              "started_utc": datetime.now(timezone.utc).isoformat(),
              "model": model, "digest": identity, "options": TEST_OPTIONS,
              "ollama_version": _json(provider, "/api/version").get("version"), "results": []}
    save_report(path, report)
    try:
        for index, case in enumerate(TEST_CASES):
            # Counterbalance order to reduce systematic first/second mode bias.
            for enabled in ((False, True) if index % 2 == 0 else (True, False)):
                if installed_digests(provider).get(model) != identity:
                    raise RuntimeError("Model identity changed during calibration")
                live = {entry.get("name") or entry.get("model")
                        for entry in _json(provider, "/api/ps")["models"]}
                if live - {model}:
                    raise RuntimeError("Another model appeared during calibration")
                row = probe(provider, model, case, enabled)
                report["results"].append(row)
                save_report(path, report)
                print(json.dumps({key: row[key] for key in
                                  ("case", "think", "passed", "wall_s", "truncated", "error", "thinking_chars")}),
                      flush=True)
    finally:
        if installed_digests(provider).get(model) == identity:
            _json(provider, "/api/chat", {"model": model, "messages": [], "stream": False, "keep_alive": 0}, timeout=30)
    if installed_digests(provider).get(model) != identity:
        raise RuntimeError("Model identity changed during calibration")
    report["complete"] = True
    report["summary"] = summarize(report["results"])
    save_report(path, report)
    print(json.dumps(report["summary"], ensure_ascii=True), flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        run(OllamaProvider(), args.model, args.output)
    except (ValueError, RuntimeError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
