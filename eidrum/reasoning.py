"""Small bounded symbolic solver for self-contained, unambiguous tasks.

Only full prompt grammars are recognized. No model-generated programs, eval,
exec, files, shell, network, or external dependencies. Refuse ambiguous,
unsupported or invalid input rather than guess what was intended.
"""
import ast
from dataclasses import dataclass
from fractions import Fraction
import operator
import re

MAX_PROMPT = 1800
MAX_VALUE = 10**12
LOGICAL_RULES = frozenset({"class_possibility", "class_entailment", "class_exclusion", "class_existential",
                           "class_existence", "class_consistency", "implication",
                           "propositional_possibility", "propositional_consistency", "partial_order"})
NUMBER = r"[0-9]{1,9}(?:[.,][0-9]{1,6})?"
INTEGER = r"[0-9]{1,9}"
IGNORE = re.I
FORMAT = re.compile(
    r"\s*(?:ответь (?:ровно |строго )?(?:только числом|только именем(?: в именительном падеже)?|"
    r"только идентификатором|только одним словом|(?:одним словом: )?да или нет)|"
    r"только (?:число|числом|одним словом)|без пояснений)[.!]?\s*$", IGNORE)
ATOMIC = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,11}")
NAMES = re.compile(r"[А-ЯЁ][а-яё]{1,20}")
LEAD = re.compile(r"^(?:подумай (?:тщательно|хорошенько|глубже)\.\s*|реши задачу:\s*)", IGNORE)


@dataclass(frozen=True)
class Solution:
    rule: str
    answer: str
    steps: tuple[str, ...]
    status: str = "solved"

    def result(self):
        return {"rule": self.rule, "result": self.answer, "steps": list(self.steps), "status": self.status}


def norm(prompt):
    """Preserve spelling and punctuation of labels; only normalize whitespace."""
    return re.sub(r"\s+", " ", prompt.strip().replace("\u00a0", " "))


def split_format(text):
    match = FORMAT.search(text)
    if match:
        # Keep the query's question mark for grammar recognizers.
        suffix = match[0].casefold()
        form = ("number" if "числ" in suffix else "boolean" if "да или нет" in suffix
                else "name" if "имен" in suffix or "идентификатор" in suffix
                else "word" if "слов" in suffix else "terse")
        return text[:match.start()].strip(), form
    return text, None


def fraction(value):
    return Fraction(value.replace(",", "."))


def display(value):
    """Exact decimal if terminating, otherwise a reduced fraction."""
    v = Fraction(value)
    sign = "-" if v < 0 else ""
    n, d = abs(v.numerator), v.denominator
    whole, rest = divmod(n, d)
    if not rest:
        return sign + str(whole)
    digits = []
    # Our inputs have at most six fractional digits; exact finite products
    # can need more, so allow up to 24 and otherwise retain the fraction.
    for _ in range(24):
        digit, rest = divmod(rest * 10, d)
        digits.append(str(digit))
        if not rest:
            return sign + str(whole) + "." + "".join(digits)
    return str(v)


def numeric(rule, value, steps):
    if abs(value) > MAX_VALUE:
        return None
    return Solution(rule, display(value), tuple(steps))


# Percent/ratio/change grammars are intentionally unitless. No assumptions
# about currency, rounding, interest schedules, mixed measurement units, etc.
PERCENT_OF = re.compile(
    rf"(?:сколько\s+(?:составляет|будет)\s+|(?:вычисли|посчитай|рассчитай)\s+)?"
    rf"(?P<p>{NUMBER})\s*%\s+от\s+(?P<n>{NUMBER})[?!.]?", IGNORE)
PERCENT_RATIO = re.compile(
    rf"сколько\s+процентов\s+(?:составляет\s+)?(?P<n>{NUMBER})\s+от\s+(?P<base>{NUMBER})[?!.]?", IGNORE)
PERCENT_CHANGE = re.compile(
    rf"(?P<op>увеличь|уменьши)\s+(?P<n>{NUMBER})\s+на\s+(?P<p>{NUMBER})\s*%[?!.]?", IGNORE)
PERCENT_DELTA = re.compile(
    rf"на\s+сколько\s+процентов\s+(?P<op>увеличилось|уменьшилось)\s+число\s+"
    rf"с\s+(?P<base>{NUMBER})\s+до\s+(?P<n>{NUMBER})[?!.]?", IGNORE)
BATCH = re.compile(
    rf"из\s+партии\s+в\s+(?P<n>{INTEGER})\s+(?:детал(?:и|ей)|издели[йя]|товар(?:а|ов)|"
    rf"элемент(?:а|ов)|объект(?:а|ов))\s+(?P<p>{NUMBER})\s*%\s+"
    rf"(?:отбраковали|забраковали)(?:,\s*(?:а\s+)?(?:затем|потом)\s+"
    rf"вернули\s+в\s+годные\s+(?P<returned>{INTEGER})\s+из\s+(?:отбракованных|забракованных))?"
    rf"\.\s+сколько\s+(?:теперь\s+)?годных(?:\s+(?:деталей|изделий|товаров|элементов|объектов))?\?", IGNORE)
LINEAR = re.compile(
    rf"(?:реши\s+уравнение|найди\s+x\s+в\s+уравнении)\s+"
    rf"(?P<a>[+-]?(?:{NUMBER})?)\s*x\s*(?P<op>[+-])\s*(?P<b>{NUMBER})\s*=\s*(?P<c>[+-]?{NUMBER})[?!.]?", IGNORE)


NATURAL_MATH_PREFIX = re.compile(r"^(?:(?:\u043f\u043e\u0441\u0447\u0438\u0442\u0430\u0439|\u0432\u044b\u0447\u0438\u0441\u043b\u0438|\u0440\u0430\u0441\u0441\u0447\u0438\u0442\u0430\u0439)(?:\s+\u0441\u043a\u043e\u043b\u044c\u043a\u043e\s+\u0431\u0443\u0434\u0435\u0442)?|\u0441\u043a\u043e\u043b\u044c\u043a\u043e\s+\u0431\u0443\u0434\u0435\u0442|calculate|compute|what\s+is)\s*[:=]?\s*", re.I)
NATURAL_MATH_OPERATORS = (
    (r"\u0443\u043c\u043d\u043e\u0436\u0438\u0442\u044c\s+\u043d\u0430|\u0443\u043c\u043d\u043e\u0436\u0438\u0442\u044c|\u043f\u043e\u043c\u043d\u043e\u0436\u0438\u0442\u044c\s+\u043d\u0430|\u043f\u043e\u043c\u043d\u043e\u0436\u0438\u0442\u044c|multiplied\s+by|multiply\s+by|times", "*"),
    (r"\u0440\u0430\u0437\u0434\u0435\u043b\u0438\u0442\u044c\s+\u043d\u0430|\u0434\u0435\u043b\u0438\u0442\u044c\s+\u043d\u0430|divided\s+by|divide\s+by", "/"),
    (r"\u043f\u043b\u044e\u0441|plus", "+"),
    (r"\u043c\u0438\u043d\u0443\u0441|minus", "-"),
)

def solve_natural_math(text):
    if not any(re.search(pattern, text, re.I) for pattern, _ in NATURAL_MATH_OPERATORS):
        return None
    source = NATURAL_MATH_PREFIX.sub("", norm(text), count=1)
    source = source.replace(chr(0x00D7), "*").replace(chr(0x00F7), "/").replace(chr(0x2212), "-")
    for pattern, symbol in NATURAL_MATH_OPERATORS:
        source = re.sub(r"(?<!\w)(?:" + pattern + r")(?!\w)", symbol, source, flags=re.I)
    source = source.replace(",", ".")
    if len(source) > 180 or not re.fullmatch(r"[0-9.()+*/\-\s]+", source): return None
    tokens = re.findall(r"(?:[0-9]+(?:\.[0-9]+)?|[()+*/-])", source)
    if not tokens or "".join(tokens) != re.sub(r"\s+", "", source): return None
    if not any(t in {"+", "-", "*", "/"} for t in tokens) or len(tokens) > 100: return None
    index = 0
    def atom():
        nonlocal index
        if index >= len(tokens): raise ValueError("missing operand")
        token = tokens[index]
        if token in {"+", "-"}:
            index += 1; value = atom(); return value if token == "+" else -value
        if token == "(":
            index += 1; value = expression_sum()
            if index >= len(tokens) or tokens[index] != ")": raise ValueError("unclosed parenthesis")
            index += 1; return value
        if token in {"*", "/", ")"}: raise ValueError("unexpected operator")
        index += 1; return fraction(token)
    def product():
        nonlocal index
        value = atom()
        while index < len(tokens) and tokens[index] in {"*", "/"}:
            op = tokens[index]; index += 1; right = atom()
            if op == "/" and right == 0: raise ZeroDivisionError
            value = value * right if op == "*" else value / right
            if abs(value) > MAX_VALUE: raise OverflowError
        return value
    def expression_sum():
        nonlocal index
        value = product()
        while index < len(tokens) and tokens[index] in {"+", "-"}:
            op = tokens[index]; index += 1; right = product()
            value = value + right if op == "+" else value - right
            if abs(value) > MAX_VALUE: raise OverflowError
        return value
    try:
        value = expression_sum()
        if index != len(tokens): return None
    except ZeroDivisionError:
        return Solution("natural_arithmetic", "Undefined: division by zero.", ("Division by zero.",), "undefined")
    except (ValueError, OverflowError, ArithmeticError): return None
    return numeric("natural_arithmetic", value, (f"Normalized expression: {' '.join(tokens)}", f"Exact result: {display(value)}."))


def solve_math(text):
    m = PERCENT_OF.fullmatch(text)
    if m:
        p, n = fraction(m["p"]), fraction(m["n"])
        return numeric("percent_of", n*p/100, (f"{display(n)} × {display(p)} / 100 = {display(n*p/100)}",))
    m = PERCENT_RATIO.fullmatch(text)
    if m:
        n, b = fraction(m["n"]), fraction(m["base"])
        if b == 0:
            return Solution("percent_ratio", "Не определено: деление на ноль.",
                            ("База расчёта равна 0.",), "undefined")
        v = n/b*100
        return numeric("percent_ratio", v, (f"{display(n)} / {display(b)} × 100 = {display(v)}%",))
    m = PERCENT_CHANGE.fullmatch(text)
    if m:
        n, p = fraction(m["n"]), fraction(m["p"])
        direction = 1 if m["op"].lower() == "увеличь" else -1
        v = n * (1 + direction*p/100)
        return numeric("percent_change", v, (f"{display(n)} × (1 {'+' if direction == 1 else '−'} {display(p)} / 100) = {display(v)}",))
    m = PERCENT_DELTA.fullmatch(text)
    if m:
        n, b = fraction(m["n"]), fraction(m["base"])
        direction = 1 if m["op"].lower() == "увеличилось" else -1
        if not b:
            return Solution("percent_delta", "Не определено: исходное число равно нулю.",
                            ("Для относительного изменения требуется ненулевая база.",), "undefined")
        if direction*(n-b) < 0:
            return Solution("percent_delta", "Условия противоречат друг другу.",
                            (f"Направление изменения не соответствует переходу с {display(b)} до {display(n)}.",),
                            "inconsistent")
        v = direction*(n-b)/b*100
        return numeric("percent_delta", v, (f"|{display(n)} − {display(b)}| / {display(b)} × 100 = {display(v)}%",))
    m = BATCH.fullmatch(text)
    if m:
        n, p = int(m["n"]), fraction(m["p"])
        returned = int(m["returned"] or 0)
        rejected = n*p/100
        # A discrete item cannot be divided or silently rounded. These are
        # exact counts; inconsistent premises are not sent as solver results.
        if not 0 <= p <= 100 or returned > rejected:
            return Solution("batch_yield", "Условия противоречат друг другу.",
                            ("Доля брака не может превышать 100%, а возврат — количество отбракованных.",),
                            "inconsistent")
        if rejected.denominator != 1:
            return Solution("batch_yield", "Недостаточно данных: не указано правило округления.",
                            (f"Расчёт даёт {display(rejected)} отбракованных; число целых деталей должно быть целым.",),
                            "underdetermined")
        v = n-rejected+returned
        return numeric("batch_yield", v, (f"Отбраковано: {n} × {display(p)} / 100 = {display(rejected)}.",
                                        f"Годных: {n} − {display(rejected)} + {returned} = {display(v)}."))
    m = LINEAR.fullmatch(text)
    if m:
        a = fraction({"": "1", "+": "1", "-": "-1"}.get(m["a"], m["a"]))
        b, c = fraction(m["b"]), fraction(m["c"])
        if m["op"] == "-":
            b = -b
        if a == 0:
            return Solution("linear_equation", "Бесконечно много решений." if b == c else "Нет решений.",
                            (f"При a = 0 остаётся равенство {display(b)} = {display(c)}.",),
                            "underdetermined" if b == c else "inconsistent")
        v = (c-b)/a
        return numeric("linear_equation", v, (f"x = ({display(c)} − ({display(b)})) / {display(a)} = {display(v)}",))
    return None


# Monadic class logic: inclusions/exclusions and explicit existence
# witnesses. Distinct existential premises may have distinct witnesses;
# universal premises alone do not imply any class is nonempty.
CLASS = r"([A-Za-z][A-Za-z0-9_]{0,11})"
INCLUSIONS = (
    re.compile(rf"все\s+{CLASS}\s+являются\s+{CLASS}", IGNORE),
    re.compile(rf"все\s+детали\s+типа\s+{CLASS}\s+имеют\s+свойство\s+{CLASS}", IGNORE),
)
EXCLUSIONS = (
    re.compile(rf"ни\s+один\s+{CLASS}\s+не\s+является\s+{CLASS}", IGNORE),
    re.compile(rf"ни\s+одна\s+деталь\s+со\s+свойством\s+{CLASS}\s+не\s+имеет\s+свойства\s+{CLASS}", IGNORE),
)
EXISTS_ONE = re.compile(rf"(?:существует|есть хотя бы один)\s+{CLASS}",IGNORE)
EXISTS_PAIR = re.compile(rf"некоторые\s+{CLASS}\s+(не\s+)?являются\s+{CLASS}",IGNORE)
POSSIBILITY = re.compile(rf"может\s+ли\s+(?:деталь\s+)?{CLASS}\s+(?:иметь|являться)\s+{CLASS}\?", IGNORE)
CLASS_QUERY_LEAD = r"следует\s+ли(?:\s+из\s+этого)?(?:\s+обязательно)?\s*,?\s+что\s+"
ENTAILMENT = re.compile(CLASS_QUERY_LEAD+rf"все\s+{CLASS}\s+являются\s+{CLASS}\?", IGNORE)
EXCLUDE_QUERY = re.compile(CLASS_QUERY_LEAD+rf"ни\s+один\s+{CLASS}\s+не\s+является\s+{CLASS}\?",IGNORE)
EXISTS_QUERY = re.compile(CLASS_QUERY_LEAD+rf"некоторые\s+{CLASS}\s+(не\s+)?являются\s+{CLASS}\?",IGNORE)
EXISTS_ONE_QUERY = re.compile(CLASS_QUERY_LEAD+rf"(?:существует|есть хотя бы один)\s+{CLASS}\?",IGNORE)
CLASS_COMPATIBLE = re.compile(r"совместимы ли (?:(?:эти|данные) )?условия\?",IGNORE)
CLASS_CONTRADICTORY = re.compile(r"противоречат ли (?:(?:эти|данные) )?условия друг другу\?",IGNORE)


def solve_classes(text):
    parts = text.split(". ")
    if not 2 <= len(parts) <= 13:
        return None
    questions = (("class_possibility", POSSIBILITY), ("class_entailment", ENTAILMENT),
                 ("class_exclusion", EXCLUDE_QUERY), ("class_existential", EXISTS_QUERY),
                 ("class_existence", EXISTS_ONE_QUERY), ("class_consistency", CLASS_COMPATIBLE),
                 ("class_contradictory", CLASS_CONTRADICTORY))
    matched = next(((rule,m) for rule,pattern in questions if (m:=pattern.fullmatch(parts[-1]))),None)
    if matched is None:
        return None
    rule,query = matched
    labels = {s.upper() for s in query.groups() if s and not s.isspace() and s.strip().casefold()!="не"}
    edges, exclusions, witnesses = [], [], []
    for premise in parts[:-1]:
        inc = next((m for pattern in INCLUSIONS if (m := pattern.fullmatch(premise))), None)
        exc = next((m for pattern in EXCLUSIONS if (m := pattern.fullmatch(premise))), None)
        if inc or exc:
            x,y = (s.upper() for s in (inc or exc).groups())
            labels.update((x,y))
            (edges if inc else exclusions).append((x,y))
        elif pair := EXISTS_PAIR.fullmatch(premise):
            x,y = pair[1].upper(),pair[3].upper()
            labels.update((x,y))
            witnesses.append(({x} if pair[2] else {x,y}, {y} if pair[2] else set(),premise))
        elif one := EXISTS_ONE.fullmatch(premise):
            x=one[1].upper()
            labels.add(x)
            witnesses.append(({x},set(),premise))
        else:
            return None
    if len(labels)>20:
        return None
    closure={x:{x} for x in labels}
    for x,y in edges:
        closure[x].add(y)
    for k in sorted(labels):
        for x in sorted(labels):
            if k in closure[x]:
                closure[x].update(closure[k])

    def expanded(positive):
        return set().union(*(closure[x] for x in positive))

    def conflict(positive,negative=frozenset()):
        combined=expanded(positive)
        forced=sorted(combined & negative)
        if forced:
            return f"{forced[0]} одновременно требуется и запрещено."
        pair=next(((x,y) for x,y in exclusions if x in combined and y in combined),None)
        return f"{pair[0]} и {pair[1]} несовместимы." if pair else ""

    consistency=rule in {"class_consistency","class_contradictory"}
    for positive,negative,source in witnesses:
        why=conflict(positive,negative)
        if why:
            steps=(f"Условие «{source}» требует существования хотя бы одного объекта.",
                   f"Его обязательные свойства: {', '.join(sorted(expanded(positive)))}. {why}")
            if consistency:
                return Solution("class_consistency","ДА" if rule=="class_contradictory" else "НЕТ",steps)
            return Solution(rule,"Условия противоречат друг другу.",steps,"inconsistent")
    if consistency:
        why=("Для каждого явно требуемого объекта существует совместимый набор свойств."
             if witnesses else "Нет требования существования объектов; классы могут быть пустыми.")
        return Solution("class_consistency","НЕТ" if rule=="class_contradictory" else "ДА",(why,))
    if rule in {"class_existential","class_existence"}:
        a=query[1].upper()
        target_positive={a}
        target_negative=set()
        if rule=="class_existential":
            b=query[3].upper()
            (target_negative if query[2] else target_positive).add(b)
        for positive,negative,source in witnesses:
            # To avoid the query, at least one required positive or negative
            # literal must be false. If no such counterexample is feasible
            # for a particular existential witness, the query is entailed.
            can_avoid=(any(not conflict(positive,negative|{x}) for x in target_positive)
                       or any(not conflict(positive|{x},negative) for x in target_negative))
            if not can_avoid:
                return Solution(rule,"ДА",(f"Объект из условия «{source}» обязательно удовлетворяет выводу.",))
        return Solution(rule,"НЕТ",("Ни одно условие существования не вынуждает объект удовлетворять выводу.",
                                     "Из одних универсальных утверждений существование не следует." if not witnesses
                                     else "Допустим набор свидетелей, в котором вывод не выполняется."))
    a,b=(s.upper() for s in query.groups())
    if rule in {"class_possibility","class_exclusion"}:
        pair_conflict=conflict({a,b})
        valid=not pair_conflict
        why=(f"Совместное членство в {a} и {b} требует {', '.join(sorted(expanded({a,b})))}."
             + (" "+pair_conflict if pair_conflict else " Запрещённой пары нет."))
        return Solution(rule,"ДА" if (valid if rule=="class_possibility" else not valid) else "НЕТ",(why,))
    # Preserve the older conservative treatment of vacuous universal
    # entailment; don't claim facts about a class that must be empty.
    if conflict({a}):
        return None
    valid=b in closure[a]
    return Solution(rule,"ДА" if valid else "НЕТ",
                    (f"Из {a} по включениям следуют {', '.join(sorted(closure[a]))}."
                     + ("" if valid else f" Включение в {b} не следует."),))


# Finite propositional logic, with signed/compound symbolic atoms, multiple
# premises, counterexamples and inconsistency checks.
def solve_conditional(text):
    from .premises import solve_propositions
    proof = solve_propositions(text)
    return Solution(proof.rule, proof.answer, proof.steps, proof.status) if proof else None


# Total/partial order over named participants. Formal labels are exact;
# common Russian inflections are matched ONLY against explicit subject
# names. Never guess a nominative form absent from the source.
ORDER = re.compile(
    r"([A-Za-z][A-Za-z0-9_]{0,11}|[А-ЯЁ][а-яё]{1,20})\s+"
    r"(?:(?:приш[её]л|пришла|стоит)\s+)?(раньше|позже|перед|после)\s+"
    r"([A-Za-z][A-Za-z0-9_]{0,11}|[А-ЯЁ][а-яё]{1,20})")
ORDER_QUERY = re.compile(r"кто\s+(?:(?:приш[её]л|пришла|стоит)\s+)?"
                         r"(?:на\s+)?(перв(?:ым|ой|ом)|втор(?:ым|ой|ом)|треть(?:им|ей|ем)|"
                         r"четв[её]рт(?:ым|ой|ом)|пят(?:ым|ой|ом)|шест(?:ым|ой|ом)|"
                         r"седьм(?:ым|ой|ом)|восьм(?:ым|ой|ом)|последн(?:им|ей|ем)|в середине)"
                         r"(?:\s+месте)?\?", IGNORE)
ORDER_HEAD = re.compile(r"в очереди\s+(?P<n>[2-8]|два|двое|три|трое|четыре|четверо|пять|шесть|семь|восемь)\s+"
                        r"(?:человек|человека):\s*", IGNORE)
COUNTS = {"два":2,"двое":2,"три":3,"трое":3,"четыре":4,"четверо":4,"пять":5,"шесть":6,"семь":7,"восемь":8}


def forms(name):
    if ATOMIC.fullmatch(name):
        return {name.casefold()}
    if not NAMES.fullmatch(name):
        return set()
    root = name[:-1]
    result = {name.casefold()}
    if name.endswith("а"):
        result |= {root+"ы", root+"и", root+"ой", root+"ою"}
    elif name.endswith("я"):
        result |= {root+"и", root+"ей", root+"ею"}
    elif name.endswith(("й", "ь")):
        result |= {root+"я", root+"ем"}
    else:
        result |= {name+"а", name+"ом"}
    return {x.casefold() for x in result}


def solve_order(text):
    count = None
    head = ORDER_HEAD.match(text)
    if head:
        n = head["n"].lower()
        count = int(n) if n.isdigit() else COUNTS[n]
        text = text[head.end():]
    parts = re.split(r"[.;]\s+", text)
    if not 2 <= len(parts) <= 25:
        return None
    query = ORDER_QUERY.fullmatch(parts[-1])
    if not query:
        return None
    matches = [ORDER.fullmatch(p) for p in parts[:-1]]
    if any(m is None for m in matches):
        return None
    names = {m[1] for m in matches}
    names.update(m[3] for m in matches if ATOMIC.fullmatch(m[3]))
    names = sorted(names, key=str.casefold)
    if not 2 <= len(names) <= 8 or count is not None and count != len(names):
        return None
    if len({n.casefold() for n in names}) != len(names):
        return None
    prefixes = ("перв", "втор", "треть", "четв", "пят", "шест", "седьм", "восьм")
    rank_text = query[1].casefold()
    if rank_text == "в середине":
        if len(names) % 2 == 0:
            return None
        rank = len(names)//2
    elif rank_text.startswith("последн"):
        rank = len(names)-1
    else:
        rank = next((i for i, p in enumerate(prefixes) if rank_text.startswith(p)), -1)
    if not 0 <= rank < len(names):
        return None
    required = [0]*len(names)
    edges = []
    for m in matches:
        subject, rel, obj = m.groups()
        candidates = [i for i, n in enumerate(names) if obj.casefold() in forms(n)]
        if len(candidates) != 1:
            return None
        a, b = names.index(subject), candidates[0]
        if a == b:
            return None
        if rel in ("позже", "после"):
            a, b = b, a
        required[b] |= 1 << a
        edges.append(f"{names[a]} < {names[b]}")
    # Subset DP: only positions in COMPLETE valid orders are accepted.
    full = (1 << len(names))-1
    can_finish = [False]*(full+1)
    can_finish[full] = True
    for mask in range(full-1, -1, -1):
        can_finish[mask] = any(not mask & (1<<i) and required[i] & mask == required[i] and
                               can_finish[mask | (1<<i)] for i in range(len(names)))
    if not can_finish[0]:
        return Solution("partial_order", "Условия противоречат друг другу.", tuple(edges), "inconsistent")
    reachable = {0}
    candidates = set()
    for pos in range(rank+1):
        following = set()
        for mask in reachable:
            for i, name in enumerate(names):
                updated = mask | 1<<i
                if updated != mask and required[i] & mask == required[i] and can_finish[updated]:
                    following.add(updated)
                    if pos == rank:
                        candidates.add(name)
        reachable = following
    if len(candidates) != 1:
        return Solution("partial_order", "Недостаточно данных для однозначного ответа.",
                        tuple(edges)+("Допустимые варианты: "+", ".join(sorted(candidates)),), "underdetermined")
    answer = next(iter(candidates))
    return Solution("partial_order", answer, tuple(edges)+(f"На позиции {rank+1} во всех допустимых порядках: {answer}.",))


# Safe static interpreter of a small integer/list expression language
# represented by Python AST nodes. Not a Python execution sandbox. Even
# recognized print(...) is NOT executed; only its argument is interpreted.
PY_PRINT = re.compile(
    r"(?i:python(?:\s+3)?\s*:\s*)?print\((.{1,350})\)\.?\s+"
    r"(?i:какое\s+число\s+напечатает\s+программа|что\s+выведет\s+(?:этот\s+)?(?:код|программа))\?")
BINOPS = {ast.Add:operator.add, ast.Sub:operator.sub, ast.Mult:operator.mul,
          ast.FloorDiv:operator.floordiv, ast.Mod:operator.mod}
CALLS = {"sum":sum, "len":len, "min":min, "max":max}


def int_value(x):
    if type(x) is not int or abs(x) > MAX_VALUE:
        raise ValueError("outside supported integer range")
    return x


def interpret(node):
    if isinstance(node, ast.Constant):
        return int_value(node.value)
    if isinstance(node, (ast.List, ast.Tuple)):
        if len(node.elts) > 64:
            raise ValueError("sequence too long")
        return [int_value(interpret(x)) for x in node.elts]
    if isinstance(node, ast.UnaryOp) and type(node.op) in (ast.UAdd, ast.USub):
        x = int_value(interpret(node.operand))
        return int_value(x if isinstance(node.op, ast.UAdd) else -x)
    if isinstance(node, ast.BinOp) and type(node.op) in BINOPS:
        a, b = int_value(interpret(node.left)), int_value(interpret(node.right))
        return int_value(BINOPS[type(node.op)](a,b))
    if isinstance(node, ast.Subscript):
        seq = interpret(node.value)
        if type(seq) is not list:
            raise ValueError("only literal sequences supported")
        if isinstance(node.slice, ast.Slice):
            bounds = [None if x is None else int_value(interpret(x))
                      for x in (node.slice.lower, node.slice.upper, node.slice.step)]
            return seq[slice(*bounds)]
        return seq[int_value(interpret(node.slice))]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in CALLS and len(node.args)==1 and not node.keywords:
        seq = interpret(node.args[0])
        if type(seq) is not list:
            raise ValueError("only literal sequences supported")
        return int_value(CALLS[node.func.id](seq))
    raise ValueError("unsupported operation")


def solve_python_shape(text):
    m = PY_PRINT.fullmatch(text)
    if not m or "#" in m[1]:
        return None
    # The outer grammar includes a user's explicit code-reading question.
    # AST size/literal bounds are checked before any symbolic arithmetic.
    try:
        tree = ast.parse(m[1], mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 96:
            return None
        value = int_value(interpret(tree.body))
    except (SyntaxError, ValueError, TypeError, ArithmeticError, IndexError, RecursionError):
        return None
    return Solution("literal_python_expression", str(value), (f"Статический разбор: {m[1]}", f"Результат: {value}. Код не запускался."))


def solve_prompt(prompt):
    """Return a proven result within the supported grammar, otherwise None."""
    if not isinstance(prompt, str) or not 1 <= len(prompt) <= MAX_PROMPT:
        return None
    text, terse = split_format(LEAD.sub("", norm(prompt), count=1))
    # Solve only the current complete prompt, never quotations, documents,
    # archive records, model suggestions, or substrings of larger requests.
    solvers = ((solve_math, {"number"}), (solve_natural_math, {None, "number"}), (solve_classes, {"boolean","word"}),
               (solve_conditional, {"boolean","word"}), (solve_order, {"name","word"}),
               (solve_python_shape, {"number"}))
    for solve, formats in solvers:
        if terse not in (None, "terse") and terse not in formats:
            continue
        result = solve(text)
        if result is not None:
            # Numeric-percent queries naturally include a percent sign unless
            # the user explicitly wanted a bare number.
            if not terse and result.status == "solved" and result.rule in {"percent_ratio","percent_delta"}:
                result = Solution(result.rule, result.answer+"%", result.steps, result.status)
            return result
    return None
