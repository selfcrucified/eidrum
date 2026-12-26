"""Conservative inference-only execution contracts for focused chat turns.

A user's visible original message remains unchanged. Formatting normalization
does not invent a value, execute generated code or certify an assistant claim.
"""
import re
from dataclasses import dataclass

FOCUSED = frozenset({"ack", "selection", "followup"})
EXECUTION_STYLE = (
    "Не приписывай задаче сведения, которых в ней нет. "
    "Не подменяй запрошенный готовый результат обещанием, примером программы или пояснением. "
    "Если нужен программный код, дай именно код."
)
# Only a direct, terminal, explicit instruction from a user message. A quoted
# example or an instruction embedded in code/text must not become a contract.
FORMAT = re.compile(
    r"(?:^|[.!?\n]\s*)((?:Ответь|Верни|Выведи|Напиши|Дай|Answer|Return|Output)\s+"
    r"(?:[^\n.!?«»\"\x60]{0,40}?\s+)?(?:только|лишь|only)\s+"
    r"[^\n.!?«»\"\x60]{1,125}[.!]?)\s*$", re.I
)
FORMAT_CHANGE = re.compile(
    r"\b(?:почему|подробн\w*|поподробнее|объясн\w*|поясн\w*|обосн\w*|расскаж\w*|"
    r"приведи\s+пример|покажи\s+пример|таблиц\w*|список|перечисл\w*|"
    r"теперь|вместо|не\s+(?:только|кодом|одним|числом)|с\s+поясн\w*|"
    r"ответь|верни|выведи|напиши|формат\w*|why|explain|detail\w*|instead|now|with\s+explanation)\b",re.I
)
OFFER_CHANGE = re.compile(
    r"\b(?:объясн\w*|поясн\w*|подробн\w*|расскаж\w*|разбер\w*|"
    r"покаж\w*\s+расч[её]т\w*|таблиц\w*|список|перечисл\w*|"
    r"привед\w*\s+пример|привест\w*\s+пример|explain|details?|example|list|table)\b",re.I
)
IDENT_FORMAT = re.compile(r"\b(?:только|лишь)\s+(?:кодом|идентификатором|обозначением)\b",re.I)
WORD_FORMAT = re.compile(r"\b(?:только|лишь)\s+(?:одним\s+словом|одно\s+слово)\b",re.I)
# Identifier patterns deliberately exclude bare numbers, versions and code
# symbols; only separated letter/digit identifiers are eligible.
IDENTIFIER = r"[A-Za-zА-Яа-яЁё]{1,12}-[0-9]{1,12}(?:-[A-Za-zА-Яа-яЁё0-9]{1,12})?"
IDENT_RE = re.compile(r"(?<![\w-])"+IDENTIFIER+r"(?![\w-])")
LITERAL_OFFER = re.compile(
    r"(?:следующий\s+(?:шаг|этап)|дальше)\s*[:—–-]\s*"
    r"(?:вывести|вернуть|напечатать)\s+(?:код|идентификатор|обозначение)\s+("+IDENTIFIER+r")[.!?]?",re.I
)
PROGRAM_REQUEST = re.compile(r"\b(?:python|javascript|typescript|powershell|bash|программ\w*|скрипт\w*|функци\w*|код\s+на|(?:напиши|создай|сгенерируй|покажи)\s+(?:\w+\s+){0,2}код)\b",re.I)
MAX_BUFFER=200


def explicit_format(text):
    """Return one terminal, direct user's format instruction, not examples."""
    text=str(text).strip()
    if not text or text.splitlines()[-1].lstrip().startswith(">"):
        return ""
    # No parsing outside a complete final plain-text sentence.
    if text.count("```")%2 or text.count('«')!=text.count('»'):
        return ""
    tail=text.rsplit("```",1)[-1][-400:]
    if tail.rstrip().endswith(("»",'"',"`")):
        return ""
    match=FORMAT.search(tail)
    if not match:
        return ""
    return match[1].strip()


def confirmation_prompt(intent,prompt):
    if intent.focus!="ack" or not intent.offer:
        return prompt
    changes_format=bool(OFFER_CHANGE.search(intent.offer))
    if not re.search(r"[а-яё]",intent.offer+prompt,re.I):
        suffix=("Carry out this latest agreed clarification." if changes_format
                else "Carry it out in the originally requested format.")
        return ("Yes, I confirm the last specific proposal in your previous answer: "
                f"“{intent.offer}”. {suffix}")
    suffix=("Выполни это последнее согласованное уточнение." if changes_format
            else "Выполни его в исходном формате.")
    return ("Да, подтверждаю последнее конкретное предложение из ответа ИИ: "
            f"«{intent.offer}». {suffix}")


@dataclass(frozen=True)
class ExecutionContract:
    instruction: str = ""
    source_id: int | None = None
    identifier: str = ""
    literal_offer: bool = False
    one_word: bool = False

    def prompt_suffix(self):
        if not self.instruction:
            return ""
        if re.search(r"[а-яё]",self.instruction,re.I):
            return "\nСоблюдай прежний явный формат пользователя: «"+self.instruction+"»"
        return '\nKeep the user’s previous explicit output format: “'+self.instruction+'”'

    def metadata(self):
        if not self.instruction:
            return {}
        result={"format_reinforced":True}
        if self.source_id is not None:
            result["format_source_message_id"]=self.source_id
        if self.identifier or self.one_word:
            result["format_normalization_eligible"]=True
        return result

    @property
    def bounded(self):
        return bool(self.identifier or self.one_word)

    def normalize(self,text):
        s=text.strip()
        if self.one_word:
            # Remove only a terminal period on a standalone Cyrillic/Latin
            # word; never erase qualifiers, several words or punctuation within.
            m=re.fullmatch(r"([A-Za-zА-Яа-яЁё]+)\.",s)
            if m:
                return m[1]
        if self.identifier:
            token=re.escape(self.identifier)
            # A complete one-line label enclosing the exact same identifier.
            # No substrings from multi-line prose, other IDs or uncertain text.
            if re.fullmatch(r"(?i:(?:(?:код|идентификатор|обозначение)(?:\s+[А-Яа-яЁёA-Za-z]{1,30}){0,2}\s*[:—–-]\s*)?)"+token+r"\.?",s):
                return self.identifier
            if self.literal_offer:
                # The confirmed offer explicitly named a literal output value.
                # A model's one-line print wrapper isn't executed; mechanically
                # remove it only if it prints that exact same literal.
                fenced=re.fullmatch(r"```(?:python)?[ \t]*\n([^\n]+)\n```",s)
                line=fenced[1].strip() if fenced else s
                if re.fullmatch(r'print\(\s*(["\'])'+token+r'\1\s*\)',line):
                    return self.identifier
        return text


def execution_contract(intent,prompt,recent,selected):
    """Find a format only in user rows actually retained by the local focus."""
    if intent.focus not in FOCUSED or FORMAT_CHANGE.search(prompt) or explicit_format(prompt):
        return ExecutionContract()
    if intent.focus=="ack" and OFFER_CHANGE.search(intent.offer):
        return ExecutionContract()
    if intent.focus=="selection" and intent.selected and OFFER_CHANGE.search(intent.options[intent.selected-1]):
        return ExecutionContract()
    source_by_id={row.get("id"):row for row in recent if row.get("id") is not None}
    # Selected rows are ordered newest first, bounded by the original task.
    # A later user constraint wins; don't resurrect earlier unrelated roots.
    users=[source_by_id.get(row.get("id"),row) for row in selected if row.get("role")=="user"]
    source=next((row for row in users if explicit_format(row.get("content",""))),None)
    if source is None:
        return ExecutionContract()
    instruction=explicit_format(source["content"])
    if any(FORMAT_CHANGE.search(r["content"]) for r in users[:users.index(source)]):
        return ExecutionContract()
    # The answer anchor and the retained excerpts, not a random archive hit.
    source_text="\n".join(row["content"] for row in selected if row.get("role") in {"assistant","user"})
    identifiers=set(IDENT_RE.findall(source_text))
    ident=""
    literal=False
    if IDENT_FORMAT.search(instruction) and len(identifiers)==1 and not PROGRAM_REQUEST.search(source["content"]):
        ident=next(iter(identifiers))
        if intent.focus=="ack":
            offer=LITERAL_OFFER.fullmatch(intent.offer.strip())
            literal=bool(offer and offer[1]==ident)
    return ExecutionContract(instruction,source.get("id"),ident,literal,bool(WORD_FORMAT.search(instruction)))


def formatted_stream(stream,contract,trace):
    """At most 200 characters buffered; pass incomplete/long answers intact.

    No second model call. Every accepted change is a lossless formatting
    normalization of a single complete visible answer; never repair semantics.
    """
    if not contract.bounded:
        yield from stream
        return
    pending=[];size=0;passthrough=False
    try:
        for chunk in stream:
            msg=chunk.get("message",{})
            content=msg.get("content","")
            if passthrough:
                yield chunk
                continue
            if msg.get("tool_calls") or msg.get("thinking") or size+len(content)>MAX_BUFFER:
                yield from pending
                pending.clear();passthrough=True
                yield chunk
                continue
            pending.append(chunk);size+=len(content)
            if chunk.get("done"):
                raw="".join(c.get("message",{}).get("content","") for c in pending)
                normalized=contract.normalize(raw) if chunk.get("done_reason") not in {"length","error"} else raw
                if raw!=normalized:
                    trace["output_format_normalized"]=True
                    final={**chunk,"message":{**msg,"content":normalized}}
                    pending.clear()
                    yield final
                else:
                    yield from pending
                    pending.clear()
                return
        yield from pending
    except Exception:
        yield from pending
        raise
    finally:
        stream.close()
