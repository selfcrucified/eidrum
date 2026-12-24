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
                                installed_digests, passed, save_report, number, host_key, digest)
from .provider import OllamaProvider
from .thinking import AUTO_BUDGET, DEPTH_BUDGETS, MANUAL_BUDGET

VERSION = "eidrum-thinking-calibration-v1"
TEST_CASES = tuple(case for case in CASES if case[1] in {"code", "deep"})
TEST_OPTIONS = {**OPTIONS, "num_predict": AUTO_BUDGET}
SWEEP_VERSION = "eidrum-thinking-depth-v1"
SWEEP_CONFIGS = (("off", False, MANUAL_BUDGET), *((depth, True, budget) for depth, budget in DEPTH_BUDGETS.items()))
SWEEP_OPTIONS = {key: value for key, value in TEST_OPTIONS.items() if key != "num_predict"}


def probe(provider, model, case, enabled, budget=AUTO_BUDGET):
    name, role, prompt, expected = case
    row = {"model": model, "case": name, "role": role, "think": enabled, "budget": budget,
           "answer": "", "thinking_chars": 0, "wall_s": None, "first_s": None,
           "load_ns": None, "eval_count": None, "finished": False, "truncated": False, "error": None}
    start = time.monotonic()
    try:
        payload = {"model": model, "messages": [{"role": "system", "content": SYSTEM},
                                               {"role": "user", "content": prompt}],
                   "stream": True, "think": enabled, "options": {**TEST_OPTIONS, "num_predict": budget}, "keep_alive": "2m"}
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



def validate_sweep(report):
    """Full exact fixture matrix, identity and typed finite metrics.

    Imported answers are untrusted data; recompute scoring and never use
    a report's claimed summary, pass flags or own recommendation.
    """
    configs = {name: (enabled, budget) for name, enabled, budget in SWEEP_CONFIGS}
    expected = {(case[0], name) for case in TEST_CASES for name in configs}
    cases = {case[0]: case for case in TEST_CASES}
    if (not isinstance(report, dict) or report.get("version") != SWEEP_VERSION
            or report.get("complete") is not True or report.get("fixture_fingerprint") != FINGERPRINT
            or report.get("options") != SWEEP_OPTIONS or not digest(report.get("digest"))
            or not digest(report.get("host_key")) or not isinstance(report.get("model"), str)
            or not 1 <= len(report["model"]) <= 200 or not isinstance(report.get("results"), list)
            or len(report["results"]) != len(expected)):
        raise ValueError("Нужен завершённый отчёт глубины мышления")
    indexed = {}
    for row in report["results"]:
        if not isinstance(row, dict) or not isinstance(row.get("case"), str) or not isinstance(row.get("depth"), str):
            raise ValueError("Некорректная запись испытания глубины")
        key = (row["case"], row["depth"])
        if key not in expected or key in indexed:
            raise ValueError("Лишнее или повторное испытание глубины")
        enabled, budget = configs[key[1]]
        if (row.get("model") != report["model"] or row.get("role") != cases[key[0]][1]
                or row.get("think") is not enabled or type(row.get("budget")) is not int or row["budget"] != budget
                or type(row.get("finished")) is not bool or type(row.get("truncated")) is not bool
                or not isinstance(row.get("answer"), str) or len(row["answer"]) > 20000
                or type(row.get("thinking_chars")) is not int or not 0 <= row["thinking_chars"] <= 1_000_000
                or (row.get("error") is not None and not isinstance(row["error"], str))
                or not number(row.get("wall_s"))
                or not all(number(row.get(field), optional=True) for field in ("first_s", "load_ns", "eval_count"))
                or (row.get("first_s") is not None and row["first_s"] > row["wall_s"])):
            raise ValueError("Некорректные данные испытания глубины")
        indexed[key] = row
    if indexed.keys() != expected:
        raise ValueError("Пропущены испытания глубины")
    return indexed


def recommend_depth(report, installed=None):
    """Advisory only: choose a quality-preserving, actually observed budget.

    At least 5/6 correct, no errors or cutoffs in the configuration, full
    non-thinking baseline, no regression on any previously correct case, and
    a strict accuracy gain. Accuracy wins first, then smallest tested ceiling.
    A budget ceiling is not a measured latency advantage.
    """
    indexed = validate_sweep(report)
    eligible = installed is None or installed.get(report["model"]) == report["digest"]
    evidence, suggestions = {}, {}
    for role in ("code", "deep"):
        cases = tuple(case for case in TEST_CASES if case[1] == role)
        stats, correct_sets = {}, {}
        for depth, enabled, budget in SWEEP_CONFIGS:
            rows = [(case, indexed[case[0], depth]) for case in cases]
            correct = {case[0] for case, row in rows if passed(row, case[3])}
            correct_sets[depth] = correct
            valid = [row for _, row in rows if row["finished"] and not row["truncated"] and row["error"] is None
                     and row["answer"].strip()]
            warm = [row["wall_s"] for row in valid if row.get("load_ns") is not None and row["load_ns"] < 1e9]
            stats[depth] = {"budget": budget, "passed": len(correct), "total": len(cases),
                            "complete": len(valid), "observed_thinking": sum(row["thinking_chars"] > 0 for _, row in rows),
                            "truncated": sum(row["truncated"] for _, row in rows),
                            "errors": sum(row["error"] is not None for _, row in rows),
                            "warm_samples": len(warm),
                            "median_warm_s": round(statistics.median(warm), 3) if warm else None}
        evidence[role] = stats
        base = correct_sets["off"]
        winner, reason = None, "no_quality_gain"
        if not eligible:
            reason = "model_identity_changed"
        elif stats["off"]["complete"] != len(cases) or stats["off"]["observed_thinking"]:
            reason = "baseline_invalid"
        else:
            candidates = [depth for depth in DEPTH_BUDGETS
                          if stats[depth]["complete"] == len(cases)
                          and stats[depth]["observed_thinking"] == len(cases)
                          and len(correct_sets[depth]) >= 5
                          and base < correct_sets[depth]]
            if candidates:
                winner = min(candidates, key=lambda depth: (-len(correct_sets[depth]), DEPTH_BUDGETS[depth]))
                reason = "quality_gain_without_regression"
        suggestions[role] = {"depth": winner, "budget": DEPTH_BUDGETS.get(winner), "reason": reason}
    return {"model": report["model"], "eligible": eligible, "suggestions": suggestions, "evidence": evidence}


def run_sweep(provider, model, path):
    identity = installed_digests(provider).get(model)
    if not identity:
        raise ValueError("Choose an exact installed text model tag with known digest")
    if provider.supports_thinking(model) is not True:
        raise ValueError("Model does not advertise native thinking support")
    if path.exists() or path.with_suffix(path.suffix + ".tmp").exists():
        raise ValueError("Choose a new report filename")
    if _json(provider, "/api/ps")["models"]:
        raise ValueError("Ollama already has a model loaded; wait until idle")
    report = {"version": SWEEP_VERSION, "fixture_fingerprint": FINGERPRINT, "complete": False,
              "started_utc": datetime.now(timezone.utc).isoformat(), "host_key": host_key(),
              "model": model, "digest": identity, "options": SWEEP_OPTIONS,
              "ollama_version": _json(provider, "/api/version").get("version"), "results": []}
    save_report(path, report)
    try:
        # 12 cases x 4 configurations. Rotate order between cases to reduce
        # first-position and warm-cache bias. Same model, context, seed,
        # temperature; only thinking mode / generation ceiling differs.
        for index, case in enumerate(TEST_CASES):
            offset = index % len(SWEEP_CONFIGS)
            for depth, enabled, budget in SWEEP_CONFIGS[offset:] + SWEEP_CONFIGS[:offset]:
                if installed_digests(provider).get(model) != identity:
                    raise RuntimeError("Model identity changed during calibration")
                live = {entry.get("name") or entry.get("model") for entry in _json(provider, "/api/ps")["models"]}
                if live - {model}:
                    raise RuntimeError("Another model appeared during calibration")
                row = probe(provider, model, case, enabled, budget)
                row["depth"] = depth
                report["results"].append(row)
                save_report(path, report)
                print(json.dumps({key: row[key] for key in ("case", "depth", "budget", "passed", "wall_s",
                                                            "truncated", "error", "thinking_chars")}), flush=True)
    finally:
        if installed_digests(provider).get(model) == identity:
            _json(provider, "/api/chat", {"model": model, "messages": [], "stream": False, "keep_alive": 0}, timeout=30)
    if installed_digests(provider).get(model) != identity:
        raise RuntimeError("Model identity changed during calibration")
    report["complete"] = True
    report["summary"] = recommend_depth(report, installed_digests(provider))
    save_report(path, report)
    print(json.dumps(report["summary"], ensure_ascii=True), flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sweep", action="store_true", help="Compare off and 512/1024/2048 native budgets (48 probes)")
    args = parser.parse_args()
    try:
        (run_sweep if args.sweep else run)(OllamaProvider(), args.model, args.output)
    except (ValueError, RuntimeError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
