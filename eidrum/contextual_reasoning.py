"""Conservative replay of exact numerical premises from recent user turns."""
from dataclasses import dataclass
import re
from .reasoning import (NUMBER, PERCENT_OF, PERCENT_RATIO, PERCENT_CHANGE,
                        PERCENT_DELTA, BATCH, LINEAR, norm, split_format,
                        fraction, solve_math, Solution)

MAX_CHAIN = 8
RULES = (PERCENT_OF, PERCENT_RATIO, PERCENT_CHANGE, PERCENT_DELTA, BATCH, LINEAR)
NUM = rf"[+-]?{NUMBER}"
RECHECK = re.compile(r"(?:перепроверь (?:ответ|расч[её]т)|проверь расч[её]т|ты ошиб(?:лась|ся)(?:\.\s*исправь ошибку)?|исправь ошибку)[.!?]?", re.I)

@dataclass(frozen=True)
class Edit:
    key: str
    new: str = ""
    old: str = ""
    percent: bool = False

def parse_edit(prompt):
    text = norm(prompt)
    if RECHECK.fullmatch(text):
        return Edit("recheck")
    for pat in (rf"замени ({NUM})(%?) на ({NUM})(%?)",
                rf"не ({NUM})(%?), а ({NUM})(%?)",
                rf"вместо ({NUM})(%?) возьми ({NUM})(%?)"):
        m = re.fullmatch(pat + r"[.!?]?", text, re.I)
        if m and m[2] == m[4]:
            return Edit("replace", m[3], m[1], bool(m[2]))
    for key, pat in (
        ("percent", rf"(?:а если|теперь) ({NUMBER})\s*%"),
        ("base", rf"а от ({NUMBER})"),
        ("batch", rf"а если (?:партия )?({NUMBER}) детал(?:и|ей)"),
        ("returned", rf"а если вернули ({NUMBER}) из (?:отбракованных|забракованных)"),
        ("right", rf"а если справа ({NUM})"),
    ):
        m = re.fullmatch(pat + r"[.!?]?", text, re.I)
        if m:
            return Edit(key, m[1])
    return None

@dataclass(frozen=True)
class Contextual:
    solution: Solution
    operation: str
    source_ids: tuple
    effective_prompt: str
    changes: tuple

    def metadata(self):
        return {"operation": self.operation, "source_message_ids": list(self.source_ids),
                "effective_prompt": self.effective_prompt, "changes": list(self.changes),
                "status": self.solution.status}

    def result(self):
        return {**self.solution.result(), "contextual_reasoning": self.metadata()}

def derive_contextual(prompt, recent):
    """Recent rows are newest first; only contiguous user amendments are replayed."""
    current = parse_edit(prompt)
    if not current:
        return None
    chain = []
    root = None
    # An attachment or non-chat role breaks the task scope. Never parse an AI reply.
    for row in recent[:2*MAX_CHAIN+2]:
        if row.get("attachments") or row.get("role") not in {"assistant", "user"}:
            return None
        if row["role"] == "assistant":
            continue
        prior = parse_edit(row["content"])
        if prior:
            chain.append((prior, row.get("id")))
            if len(chain) >= MAX_CHAIN:
                return None
        else:
            root = row
            break
    if not root:
        return None
    original = norm(root["content"])
    body, form = split_format(original)
    if form not in {None, "number", "terse"}:
        return None
    suffix = original[len(body):]
    ids = [root.get("id")]
    changes = []
    for edit, source in list(reversed(chain)) + [(current, None)]:
        match = next((m for pattern in RULES if (m := pattern.fullmatch(body))), None)
        if not match or solve_math(body) is None:
            return None
        groups = match.groupdict()
        numeric = [k for k,v in groups.items() if k != "op" and v is not None and re.fullmatch(NUM,v)]
        if edit.key == "recheck":
            pass
        elif edit.key == "replace":
            candidates = [k for k in numeric if fraction(groups[k]) == fraction(edit.old)
                          and (not edit.percent or k == "p")]
            if len(candidates) > 1:
                if source is not None:
                    return None
                solution = Solution("contextual_ambiguity", "Уточни, какой параметр заменить?", (), "underdetermined")
                return Contextual(solution,"clarify",tuple(i for i in ids if i is not None),body+suffix,tuple(changes))
            if len(candidates) != 1:
                return None
            key = candidates[0]
            a,b = match.span(key)
            body = body[:a] + edit.new + body[b:]
            changes.append({"parameter":key,"old":groups[key],"new":edit.new})
        else:
            key = {"percent":"p","base":"base" if "base" in groups else "n",
                   "batch":"n","returned":"returned","right":"c"}[edit.key]
            if key not in groups or (edit.key in {"batch","returned"} and match.re != BATCH):
                return None
            if edit.key == "base" and match.re not in (PERCENT_OF,PERCENT_RATIO):
                return None
            if groups[key] is None and key == "returned":
                pos = body.index(".",match.end("p"))
                body = body[:pos]+", затем вернули в годные "+edit.new+" из отбракованных"+body[pos:]
            elif groups[key] is not None:
                a,b = match.span(key)
                body = body[:a]+edit.new+body[b:]
            else:
                return None
            changes.append({"parameter":key,"old":groups[key],"new":edit.new})
        if source is not None:
            ids.append(source)
    solution = solve_math(body)
    if solution is None:
        return None
    return Contextual(solution,"recheck" if current.key == "recheck" else "amend",
                      tuple(i for i in ids if i is not None),body+suffix,tuple(changes))
