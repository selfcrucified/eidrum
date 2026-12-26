"""Bounded replay of explicit premises from the current dialogue, never AI replies."""
from dataclasses import dataclass
import re
from .reasoning import (NUMBER, PERCENT_OF, PERCENT_RATIO, PERCENT_CHANGE,
                        PERCENT_DELTA, BATCH, LINEAR, norm, split_format,
                        fraction, solve_prompt, Solution, LEAD)

MAX_CHAIN = 24
RULES = (PERCENT_OF, PERCENT_RATIO, PERCENT_CHANGE, PERCENT_DELTA, BATCH, LINEAR)
NUM = rf"[+-]?{NUMBER}"
RECHECK = re.compile(r"(?:перепроверь (?:ответ|расч[её]т)|проверь расч[её]т|ты ошиб(?:лась|ся)(?:\.\s*исправь ошибку)?|исправь ошибку)[.!?]?", re.I)
NEUTRAL = re.compile(r"(?:спасибо(?: большое)?|понял[аи]?|понятно|ясно)[.! ]*", re.I)
# Labels refer to the role of a number in a specific grammar, not merely its value.
PARAMETERS = {
    PERCENT_OF: {"p":("процент",("процент","проценты")), "n":("база расчёта",("база","базу","база расчёта","база расчета","число","исходное число"))},
    PERCENT_RATIO: {"n":("часть",("часть","числитель","число")), "base":("база расчёта",("база","базу","база расчёта","база расчета","знаменатель"))},
    PERCENT_CHANGE: {"n":("исходное число",("число","исходное число","база","базу")), "p":("процент",("процент","проценты"))},
    PERCENT_DELTA: {"base":("исходное число",("исходное число","старое значение","начальное значение","база","базу")), "n":("новое число",("новое число","новое значение","конечное значение"))},
    BATCH: {"n":("размер партии",("размер партии","партия","партию","число деталей","количество деталей")), "p":("процент брака",("процент","проценты","процент брака","доля брака")), "returned":("число возвращённых",("возврат","число возвращённых","число возвращенных","количество возвращённых","количество возвращенных"))},
    LINEAR: {"a":("коэффициент при x",("коэффициент","коэффициент при x")), "b":("свободный член",("свободный член","слагаемое")), "c":("правая часть",("правая часть","правую часть","число справа"))},
}
LABELS = frozenset(alias for fields in PARAMETERS.values() for _, aliases in fields.values() for alias in aliases)
LOGICAL_RULES = {"class_possibility", "class_entailment", "implication", "partial_order"}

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
    if re.fullmatch(r"(?:отмени замену|не меняй|оставь как было)[.!?]?", text, re.I):
        return Edit("cancel")
    label = re.sub(r"^(?:именно|меняй|замени)\s+", "", text.casefold()).rstrip(".!?").strip()
    if label in LABELS:
        return Edit("resolve", label)
    for pat in (r'замени условие «([^«»\r\n]{1,140})» на «([^«»\r\n]{1,140})»',
                r'замени условие "([^"\r\n]{1,140})" на "([^"\r\n]{1,140})"'):
        m = re.fullmatch(pat + r"[.!?]?", text, re.I)
        if m:
            return Edit("premise", m[2], m[1])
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
    options: tuple = ()

    def metadata(self):
        result = {"operation": self.operation, "source_message_ids": list(self.source_ids),
                  "effective_prompt": self.effective_prompt, "changes": list(self.changes),
                  "status": self.solution.status}
        if self.options:
            result["pending_options"] = list(self.options)
        return result

    def result(self):
        return {**self.solution.result(), "contextual_reasoning": self.metadata()}


def _match(body):
    return next((m for pattern in RULES if (m := pattern.fullmatch(body))), None)


def _typed_key(edit, match):
    if match is None:
        return None
    groups = match.groupdict()
    key = {"percent":"p", "base":"base" if "base" in groups else "n",
           "batch":"n", "returned":"returned", "right":"c"}.get(edit.key)
    if key not in groups or (edit.key in {"batch","returned"} and match.re != BATCH):
        return None
    if edit.key == "base" and match.re not in (PERCENT_OF, PERCENT_RATIO):
        return None
    return key


def _numeric_candidates(edit, match):
    if match is None:
        return []
    return [k for k,v in match.groupdict().items() if k != "op" and v is not None
            and re.fullmatch(NUM,v) and fraction(v) == fraction(edit.old)
            and (not edit.percent or k == "p")]


def _options(match, keys):
    return tuple({"parameter":k, "label":PARAMETERS[match.re][k][0],
                  "value":match[k]+("%" if k=="p" else "")} for k in keys)


def _resolve_key(edit, match, pending_edit, keys):
    if edit.key == "resolve":
        matched = [k for k in keys if edit.new in PARAMETERS[match.re][k][1]]
    elif edit.key == "replace" and fraction(edit.old)==fraction(pending_edit.old) and fraction(edit.new)==fraction(pending_edit.new):
        matched = [k for k in _numeric_candidates(edit,match) if k in keys]
    elif edit.key in {"percent","base","batch","returned","right"} and fraction(edit.new)==fraction(pending_edit.new):
        matched = [k for k in keys if k == _typed_key(edit,match)]
    else:
        matched = []
    return matched[0] if len(matched)==1 else None


def derive_contextual(prompt, recent):
    """Replay at most MAX_CHAIN user turns in one contiguous task scope.

    Pending ambiguities are reconstructed from explicit user turns alone; no
    assistant message text or model-generated state is trusted. Neutral thanks
    can be crossed, but unrelated user turns, non-chat roles and files stop replay.
    """
    current = parse_edit(prompt)
    if not current:
        return None
    chain = []
    root = None
    count = 0
    for row in recent[:2*MAX_CHAIN+2]:
        if row.get("attachments") or row.get("role") not in {"assistant","user"}:
            return None
        if row["role"] == "assistant":
            continue
        prior = parse_edit(row["content"])
        if prior or NEUTRAL.fullmatch(norm(row["content"])):
            count += 1
            if prior:
                chain.append((prior,row.get("id")))
            if count >= MAX_CHAIN:
                if not chain:
                    return None
                # Do not let the model guess an old premise outside the
                # bounded replay window, even when the archive has it.
                ids = tuple(i for _,i in reversed(chain) if i is not None)
                result = Solution("contextual_window", "Цепочка изменений слишком длинная для точной проверки. Повтори исходные условия с актуальными значениями?", (), "underdetermined")
                return Contextual(result,"clarify",ids,"",())
        else:
            root = row
            break
    if not root:
        return None
    original = norm(root["content"])
    solution = solve_prompt(original)
    if solution is None:
        return None
    lead = LEAD.match(original)
    prefix = original[:lead.end()] if lead else ""
    body, _ = split_format(original[len(prefix):])
    suffix = original[len(prefix)+len(body):]
    ids = [root.get("id")]
    changes = []
    pending = None

    def output(result, op, options=()):
        return Contextual(result,op,tuple(i for i in ids if i is not None),prefix+body+suffix,tuple(changes),options)

    def clarify(message, options=()):
        return output(Solution("contextual_ambiguity",message,(),"underdetermined"),"clarify",options)

    def pending_question():
        m = _match(body)
        choices = _options(m,pending[1])
        labels = " или ".join(f"{o['label']} ({o['value']})" for o in choices)
        return clarify(f"Уточни, какой параметр заменить: {labels}?",choices)

    for edit, source in list(reversed(chain)) + [(current,None)]:
        last = source is None
        match = _match(body)
        new_body = None
        change = None
        key = None
        value = edit.new

        if pending:
            if edit.key == "cancel":
                pending = None
            else:
                key = _resolve_key(edit,match,*pending)
                if key is None:
                    if last:
                        return pending_question()
                else:
                    value = pending[0].new
                    pending = None
        elif edit.key in {"resolve","cancel"}:
            # A bare label/cancel without a pending question is ordinary chat.
            return None
        elif edit.key == "recheck":
            pass
        elif edit.key == "premise":
            # Replace only a whole, explicitly quoted premise of a recognized
            # logical task; never a substring or the queried conclusion.
            if solution.rule not in LOGICAL_RULES:
                return None
            parts = body.split(". ")
            found = [i for i,p in enumerate(parts[:-1]) if p.casefold()==edit.old.rstrip(".").casefold()]
            if len(found)==1 and not re.search(r"[.!?]",edit.new.rstrip(".")):
                parts[found[0]] = edit.new.rstrip(".")
                new_body = ". ".join(parts)
                change = {"parameter":"premise","old":edit.old,"new":edit.new}
            elif last:
                return clarify("Не нашла однозначного исходного условия. Какое условие из задачи заменить?")
        elif edit.key == "replace":
            if match is None:
                return None
            candidates = _numeric_candidates(edit,match)
            if len(candidates)>1:
                pending = (edit,candidates)
                if last:
                    return pending_question()
            elif len(candidates)==1:
                key = candidates[0]
            elif last:
                return clarify(f"В текущих условиях нет параметра {edit.old}{'%' if edit.percent else ''}. Какое значение заменить?")
        else:
            key = _typed_key(edit,match)
            if key is None:
                return None

        if key is not None:
            old = match[key]
            if old is None and key == "returned":
                pos = body.index(".",match.end("p"))
                new_body = body[:pos]+", затем вернули в годные "+value+" из отбракованных"+body[pos:]
            elif old is not None:
                a,b = match.span(key)
                new_body = body[:a]+value+body[b:]
            else:
                return None
            change = {"parameter":key,"old":old,"new":value}

        if new_body is not None:
            candidate = solve_prompt(prefix+new_body+suffix)
            if candidate is None or candidate.rule != solution.rule:
                if last:
                    return clarify("Не могу однозначно пересчитать с таким условием. Уточни допустимое значение или формулировку?")
            else:
                body, solution = new_body, candidate
                changes.append(change)
        if not last:
            ids.append(source)
    if pending:
        return pending_question()
    op = {"recheck":"recheck","resolve":"resolve","cancel":"cancel"}.get(current.key,"amend")
    return output(solution,op)
