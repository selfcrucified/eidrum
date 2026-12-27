"""Finite propositional proofs for a deliberately explicit request grammar.

This is not a natural-language truth oracle. Atoms are either formal Latin
labels or exactly repeated simple assertions. User premises are assumptions,
never claims about the external world. No model, network, memory or eval.
"""
from dataclasses import dataclass
import re

MAX_ATOMS = 10
MAX_PREMISES = 16
MAX_TERMS = 4
LABEL = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,11}")
NATURAL = re.compile(r"[A-Za-zА-Яа-яЁё0-9_-]+(?: [A-Za-zА-Яа-яЁё0-9_-]+){1,9}")
# Natural statements cannot contain operators or modality whose scope would
# require semantic parsing. We only compare exact repeated simple literals.
AMBIGUOUS = re.compile(
    r"\b(?:и|или|либо|если|не|ни|только|когда|потому|котор\w*|все|кажд\w*|"
    r"некотор\w*|может|могут|возможно|вероятно|предполож\w*|"
    r"and|or|not|if|only|all|some|may|might|possibly)\b", re.I)
ENTAILS = re.compile(r"следует ли(?: из этого)? обязательно,? что (.+)\?", re.I)
POSSIBLE = re.compile(r"(?:возможно ли|может ли быть истинно),? что (.+)\?", re.I)
CONSISTENT = re.compile(r"совместимы ли (?:(?:эти|данные) )?условия\?", re.I)
CONTRADICTORY = re.compile(r"противоречат ли (?:(?:эти|данные) )?условия друг другу\?", re.I)
NEGATION = re.compile(r"неверно, что (.+)", re.I)
SIMPLE_NEGATION = re.compile(r"([а-яё][а-яё0-9_-]{1,39}) не ([а-яё][а-яё0-9_-]{1,39})",re.I)


@dataclass(frozen=True)
class Literal:
    atom: str
    positive: bool = True


@dataclass(frozen=True)
class Expression:
    terms: tuple[Literal, ...]
    any_term: bool = False

    def atoms(self):
        return {term.atom for term in self.terms}


@dataclass(frozen=True)
class Premise:
    source: str
    consequent: Expression
    antecedent: Expression | None = None

    def atoms(self):
        return self.consequent.atoms() | (self.antecedent.atoms() if self.antecedent else set())


@dataclass(frozen=True)
class Proof:
    rule: str
    answer: str
    steps: tuple[str, ...]
    status: str = "solved"


def literal(text):
    text = text.strip()
    positive = True
    neg = NEGATION.fullmatch(text)
    if neg:
        text, positive = neg[1], False
    elif text.casefold().startswith("не "):
        # A leading "не" has unambiguous scope only for a named symbol.
        text, positive = text[3:], False
        if not LABEL.fullmatch(text):
            return None
    elif simple := SIMPLE_NEGATION.fullmatch(text):
        # Only a two-word subject/predicate form. It must still match an
        # exact atom in the rule set (or an explicitly opposite premise).
        text,positive = f"{simple[1]} {simple[2]}",False
    if LABEL.fullmatch(text):
        return Literal(text.casefold(), positive)
    if len(text) > 90 or not NATURAL.fullmatch(text) or AMBIGUOUS.search(text):
        return None
    # Bare English words in long phrases are not implicit formal variables.
    return Literal(text.casefold(), positive)


def expression(text):
    text = text.strip()
    # Compounds are accepted only over explicit symbolic labels. In ordinary
    # speech "или" is ambiguous; require the explicit inclusive qualifier.
    inclusive = bool(re.search(r" \(или оба\)$", text, re.I))
    if inclusive:
        text = re.sub(r" \(или оба\)$", "", text, flags=re.I)
    separator = r" или " if inclusive else r" и "
    parts = re.split(separator, text, flags=re.I)
    if inclusive or len(parts) > 1:
        if not 2 <= len(parts) <= MAX_TERMS:
            return None
        terms = tuple(literal(part) for part in parts)
        if any(term is None or not LABEL.fullmatch(term.atom) for term in terms):
            return None
        return Expression(terms, inclusive)
    term = literal(text)
    return Expression((term,)) if term else None


def premise(text):
    if not text.casefold().startswith("если "):
        consequent = expression(text)
        return Premise(text, consequent) if consequent else None
    # "Неверно, что ..." contains a comma too. Require exactly one valid
    # split; never guess which comma separates antecedent and consequence.
    body = text[5:]
    options = []
    for split in re.finditer(r", ", body):
        left = expression(body[:split.start()])
        right = expression(re.sub(r"^то ", "", body[split.end():], flags=re.I))
        if left is not None and right is not None:
            options.append(Premise(text, right, left))
    return options[0] if len(options) == 1 else None


def intersection(masks, full):
    result = full
    for mask in masks:
        result &= mask
    return result


def solve_propositions(text):
    """Prove entailment, possibility or consistency over at most 10 atoms."""
    parts = text.split(". ")
    if not 2 <= len(parts) <= MAX_PREMISES + 1:
        return None
    query = None
    if match := ENTAILS.fullmatch(parts[-1]):
        mode, rule = "entails", "implication"
        query = expression(match[1])
    elif match := POSSIBLE.fullmatch(parts[-1]):
        mode, rule = "possible", "propositional_possibility"
        query = expression(match[1])
    elif CONSISTENT.fullmatch(parts[-1]):
        mode, rule = "consistent", "propositional_consistency"
    elif CONTRADICTORY.fullmatch(parts[-1]):
        mode, rule = "contradictory", "propositional_consistency"
    else:
        return None
    if mode in {"entails", "possible"} and query is None:
        return None
    premises = [premise(part) for part in parts[:-1]]
    if any(item is None for item in premises):
        return None
    atoms = set().union(*(item.atoms() for item in premises))
    # Do not silently interpret unrelated natural-language utterances as
    # independent logical variables. They must be introduced by a rule or
    # explicitly repeated with opposite polarity; symbolic labels are exact.
    rule_atoms = set().union(*(item.atoms() for item in premises if item.antecedent is not None))
    polarities = {}
    for item in premises:
        if item.antecedent is None and len(item.consequent.terms) == 1:
            term = item.consequent.terms[0]
            polarities.setdefault(term.atom, set()).add(term.positive)
    named = rule_atoms | {atom for atom, values in polarities.items() if len(values) == 2}
    if query is not None:
        atoms |= query.atoms()
    if not 1 <= len(atoms) <= MAX_ATOMS or any(not LABEL.fullmatch(atom) and atom not in named for atom in atoms):
        return None

    # A bit for every assignment, represented by Python big integers. Bound
    # to 1024 assignments; no external SAT library or subprocess required.
    atoms = sorted(atoms)
    count = 1 << len(atoms)
    full = (1 << count) - 1
    truth = {atom: sum(1 << world for world in range(count) if world & (1 << i))
             for i, atom in enumerate(atoms)}

    def mask(expr):
        result = 0 if expr.any_term else full
        for term in expr.terms:
            value = truth[term.atom]
            if not term.positive:
                value ^= full
            result = result | value if expr.any_term else result & value
        return result

    constraints = [mask(item.consequent) if item.antecedent is None
                   else (full ^ mask(item.antecedent)) | mask(item.consequent)
                   for item in premises]
    valid = intersection(constraints, full)
    if not valid:
        # A small inclusion-minimal unsatisfiable core. It is not necessarily
        # the globally shortest core; every retained premise is necessary.
        core = list(range(len(constraints)))
        for index in core[:]:
            remaining = [i for i in core if i != index]
            if not intersection((constraints[i] for i in remaining), full):
                core = remaining
        steps = ("Нет ни одного набора истинности, совместимого со всеми условиями.",
                 *("Конфликтующее условие: " + premises[i].source + "." for i in core))
        if mode in {"consistent", "contradictory"}:
            return Proof(rule, "ДА" if mode == "contradictory" else "НЕТ", steps)
        # No explosion: do not claim that arbitrary conclusions follow
        # merely because inconsistent premises have no satisfying model.
        return Proof(rule, "Условия противоречат друг другу.", steps, "inconsistent")

    def witness(worlds):
        world = (worlds & -worlds).bit_length() - 1
        return "; ".join(f"{atom}: {'истина' if world & (1 << i) else 'ложь'}" for i, atom in enumerate(atoms))

    summary = f"Совместимых наборов истинности: {valid.bit_count()}."
    if mode in {"consistent", "contradictory"}:
        return Proof(rule, "ДА" if mode == "consistent" else "НЕТ",
                     (summary, "Пример совместимого набора: " + witness(valid) + "."))
    yes, no = valid & mask(query), valid & (full ^ mask(query))
    if mode == "entails":
        if not no:
            return Proof(rule, "ДА", (summary, "Вывод истинен во всех совместимых наборах."))
        return Proof(rule, "НЕТ", (summary, "Контрпример: " + witness(no) + ".",
                    "Вывод не обязан быть истинным." if yes else "Вывод ложен во всех совместимых наборах."))
    if yes:
        return Proof(rule, "ДА", (summary, "Пример, где вывод истинен: " + witness(yes) + "."))
    return Proof(rule, "НЕТ", (summary, "Нет совместимого набора, где вывод истинен."))
