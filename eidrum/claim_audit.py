"""Bounded literal comparison; deliberately not semantic fact checking."""
import re
from decimal import Decimal
from datetime import date

SOURCE_LIMIT = 12000
ANSWER_LIMIT = 24000
CHECK_LIMIT = 24
REFERENCE = re.compile(r"\[E\d{1,20}\]")
WEAK = {"assistant", "archive", "historical", "retired", "relationship", "tool_error"}
CODE = re.compile(r"```[\s\S]*?(?:```|$)|~~~[\s\S]*?(?:~~~|$)|`[^`\n]*`")
# Separate sentences but keep citations immediately after punctuation with the
# preceding sentence. Do not split dates, decimals or semantic versions.
SENTENCE = re.compile(r"[.!?](?:\s*\[E\d{1,20}\])*(?=\s+|$)|\n+")
QUALIFIED = re.compile(
    r"\b(?:если|например|допустим|предполож\w*|примерно|около|приблизительно|"
    r"рассчит\w*|расч[её]т\w*|вычисл\w*|разниц\w*|не|нет|было бы|"
    r"if|example|approximately|about|estimate\w*|assuming|not|instead|difference|"
    r"calculated|would|could|may|might)\b", re.I
)
DATE = re.compile(r"(?<![\w.])(?:\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{4})(?!\w|\.\d)")
VERSION = re.compile(r"(?<![\w.])(?:v\s*|верси(?:я|и|ю)\s+|version\s+)(\d+\.\d+\.\d+(?:[-+][\w-]+(?:\.[\w-]+)*)?)(?!\w|\.\d)", re.I)
# Source versions may be bare numbers (e.g. JSON); a bounded token, not a
# substring of a different version.
# Only an explicitly labeled, separated letter-digit literal, not a
# generic number or an arbitrary occurrence of a hyphenated word.
IDENTIFIER = re.compile(
    r"(?<!\w)(?:серийный\s+номер|идентификатор|код(?:\s+(?:гарантии|партии|детали|заказа))?|номер\s+партии|serial\s+number|identifier|batch\s+code)\s*(?:[:=—–-]\s*)?"
    r"([A-Za-zА-Яа-яЁё]{1,12}-[0-9]{1,12}(?:-[A-Za-zА-Яа-яЁё0-9]{1,12})?)(?![\w-])",re.I)
QUOTE = re.compile(r"(?:цитат[аы]:?\s*|дословно:?\s*|quote:?\s*|verbatim:?\s*)(?:«([^»\n]{8,160})»|\"([^\"\n]{8,160})\")", re.I)
METRIC = re.compile(
    r"(?<!\w)(?P<metric>ram(?:\s+usage)?|озу|оперативная память|cpu(?:\s+usage)?|цп|процессор)"
    r"\s*(?:(?:загружен[ао]?\s+на|использован[ао]?\s+на|usage\s+is|is|составляет)\s+|[:=–—-]\s*)?"
    r"(?P<number>[0-9]{1,3}(?:[.,][0-9]{1,4})?)\s*%(?!\w)", re.I
)


def _decimal(value):
    return Decimal(str(value).replace(",", "."))


def _date(value):
    try:
        if "-" in value:
            return date.fromisoformat(value)
        d, m, y = map(int, value.split("."))
        return date(y, m, d)
    except ValueError:
        return None


def _normalized(text):
    return " ".join(text.casefold().split())


def _sentences(text):
    text = CODE.sub("\n", text[:ANSWER_LIMIT])
    start = 0
    for end in SENTENCE.finditer(text):
        yield text[start:end.end()]
        start = end.end()
    yield text[start:]


def audit_claims(answer, evidence):
    """Compare explicit literals only to their own cited, delivered fragments.

    Evidence is ephemeral: {id: {text, kind, truncated, metrics}}. Missing
    text is not falsity; even a matching literal does not prove a proposition.
    """
    checked = matched = skipped = 0
    issues, weak_ids, seen = [], set(), set()
    for sentence in _sentences(answer):
        refs = list(dict.fromkeys(REFERENCE.findall(sentence)))
        ids = [ref[1:-1] for ref in refs if ref[1:-1] in evidence]
        if not ids:
            continue
        selected = [evidence[ref] for ref in ids]
        # Never silently ignore an unknown/undelivered citation or combine
        # nearby statements across sentence boundaries.
        if len(ids) != len(refs):
            continue
        if all(s["kind"] in WEAK for s in selected):
            weak_ids.update(ids)
        plain = REFERENCE.sub("", sentence)
        if QUALIFIED.search(plain):
            continue
        # Quoted material is not a separate assertion about the machine.
        quotes = [m[1] or m[2] for m in QUOTE.finditer(plain)]
        plain = re.sub(r'«[^»\n]*»|"[^"\n]*"', "", plain)
        def candidates():
            for m in METRIC.finditer(plain):
                field = "ram_percent" if m["metric"].casefold().startswith(("ram", "озу", "оперативная")) else "cpu_percent"
                # Check the matching field, not a different metric or a
                # mixture of current and historical data.
                if len(selected) == 1 and field in selected[0].get("metrics", {}):
                    expected = _decimal(selected[0]["metrics"][field])
                    actual = _decimal(m["number"])
                    # Respect precision (e.g. 37% for measured 37.2%).
                    tolerance = Decimal("0.5") * Decimal(10) ** actual.as_tuple().exponent
                    yield "metric", m["metric"] + " " + m["number"] + "%", lambda: abs(actual-expected) <= tolerance
            # Generic percentages may be derived, estimated or unrelated.
            source_dates = None
            for m in DATE.finditer(plain):
                value = _date(m[0])
                if value is not None:
                    if source_dates is None:
                        source_dates = {_date(d[0]) for s in selected for d in DATE.finditer(s["text"])}
                    yield "date", m[0], lambda: value in source_dates
            for m in VERSION.finditer(plain):
                value = m[1]
                pattern = re.compile(r"(?<![\w.])v?" + re.escape(value) + r"(?![\w+-]|\.\w)", re.I)
                yield "version", value, lambda: any(pattern.search(s["text"]) for s in selected)
            for m in IDENTIFIER.finditer(plain):
                value=m[1]
                pattern=re.compile(r"(?<![\w-])"+re.escape(value)+r"(?![\w-])")
                yield "identifier",value,lambda: any(pattern.search(s["text"]) for s in selected)
            normalized_sources = None
            for quote in quotes:
                if normalized_sources is None:
                    normalized_sources = [_normalized(s["text"]) for s in selected]
                yield "quote", quote, lambda: any(_normalized(quote) in s for s in normalized_sources)
        for kind, value, compare in candidates():
            key = (kind, value, tuple(ids))
            if key in seen:
                continue
            seen.add(key)
            if checked + skipped >= CHECK_LIMIT:
                break
            found = compare()
            if not found and kind != "metric" and any(s["truncated"] for s in selected):
                skipped += 1
                continue
            checked += 1
            if found:
                matched += 1
            else:
                issues.append({"kind": kind, "value": value[:160], "sources": ids})
        if checked + skipped >= CHECK_LIMIT:
            break
    return {"checked": checked, "matched": matched, "issues": issues, "skipped_truncated": skipped,
            "weak_only_sources": sorted(weak_ids, key=lambda x: int(x[1:])),
            "limited": checked + skipped >= CHECK_LIMIT or len(answer) > ANSWER_LIMIT}
