"""Small, CPU-only episodic memory retrieval and bounded context construction."""

import re
from datetime import datetime

# Character limits intentionally approximate token costs. Full original messages
# live in SQLite; these limits apply only to historical input for inference.
RECENT_CHARS = 6000
RECENT_MESSAGES = 16
FACT_CHARS = 2400
RECALL_CHARS = 3200
RECALL_LIMIT = 8
EXCERPT_CHARS = 520

STOP_WORDS = frozenset("""
а и в во на не но за из по с у к для от до о об про что это как когда какой какая
какие каким каких где кто зачем почему если чтобы чем там тут так тогда уже еще
ещё вот был была было были мы ты я он она они мне меня тебе тебя мой моя моё
моего своем своей свой свои наш наша ваши этот эта эти того то же ли бы да нет
можешь скажи расскажи помнишь вспомни напомни помни память обсуждали говорил
говорила написала писал раньше пожалуйста нужно надо был бы опять продолжим
продолжаем продолжай остановились остановился остановилась делали обсуждали
закончили потом дальше сейчас последнее прошлый прошлое чат чате
продолжи продолжить продолжение возобнови доделай пили газуй продолжим продолжать
continue resume
the a an and or to in of for on is are was were be been with you your me my i
what how where when why who did do can could please remember recall tell said
""".split())


def keywords(text):
    """Normalize Unicode and retain meaningful terms; prefix search tolerates common inflections."""
    tokens = re.findall(r"[^\W_]+", text.casefold(), flags=re.UNICODE)
    result = []
    for token in tokens:
        if len(token) < 3 or token in STOP_WORDS or token in result:
            continue
        result.append(token[:80])
    # Longer identifiers and nouns tend to be more selective. Keep the query bounded.
    return sorted(result, key=lambda token: -len(token))[:12]


def resume_intent(text):
    return bool(re.search(r"\b(где (?:мы )?остановились|что (?:мы )?(?:делали|обсуждали)|"
                          r"продолжаем|продолжим|продолжай|продолжи|продолжить|возобнови|доделай|пили дальше|"
                          r"что осталось|что дальше|следующий (?:шаг|этап)|с чего продолжить|(?:назови|укажи|выведи) только (?:код|идентификатор) следующего (?:шага|этапа)|continue|resume|where did we leave off|next step)\b",
                          text.casefold()))


def prefix(token):
    # Russian suffixes vary; keep a conservative prefix only for longer words.
    if re.fullmatch(r"[а-яё]{6,}", token):
        return token[:-2] if len(token) <= 8 else token[:-3]
    return token


def fts_query(terms):
    # Tokens contain only Unicode alphanumerics; quotes prevent FTS operators.
    return " OR ".join('"' + prefix(term) + '"*' for term in terms)


def relevance(text, terms):
    lower = text.casefold()
    return sum(3 if term in lower else 1 if prefix(term) in lower else 0 for term in terms)


def excerpt(text, terms, limit=EXCERPT_CHARS):
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    lower = text.casefold()
    positions = [pos for term in terms if (pos := lower.find(prefix(term))) >= 0]
    start = max(0, min(positions, default=0) - 100)
    end = min(len(text), start + limit - 2)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def select_facts(memories, terms, budget=FACT_CHARS, semantic_scores=None, *, sources=None):
    """Prioritize relevant facts, then recent saved preferences, without unbounded prompts."""
    semantic_scores = semantic_scores or {}
    project_keys = {(m.get("persona_id"),m.get("fact_key")) for m in memories
                    if m.get("project_id") is not None and m.get("fact_key")}
    memories = [m for m in memories if m.get("project_id") is not None
                or (m.get("persona_id"),m.get("fact_key")) not in project_keys]
    ranked = sorted(memories, key=lambda item: (
        -(relevance(item.get("fact_key","") + " " + item["category"] + " " + item["content"], terms) +
          3 * semantic_scores.get(item.get("id"), 0))))
    lines = []
    for item in ranked:
        scope = "Общая" if item["persona_id"] is None else "Личная"
        if item.get("project_id") is not None:
            scope += " · проект"
        key = (" · " + item["fact_key"][:80]) if item.get("fact_key") else ""
        when = (" · с " + datetime.fromtimestamp(item["valid_from"]).strftime("%d.%m.%Y")) if item.get("valid_from") else ""
        label = f"- [{scope} · {item['category'][:60]}{key}{when}] "
        if budget < len(label) + 35:
            break
        line = label + excerpt(item["content"], terms, min(520, budget - len(label) - 1))
        lines.append(line)
        if sources is not None:
            sources.append({"fact_id": item["id"]})
        budget -= len(line) + 1
    return lines


def archive_access(chat, before_id=None):
    """One scope gate shared by lexical recall and associative traversal."""
    mode=chat.get("memory_mode","shared")
    profile=chat.get("persona_profile_id")
    scopes=([0] if mode=="shared" else
            [profile] if mode=="personal" and profile is not None else
            [0,profile] if mode=="mixed" and profile is not None else [])
    clauses,params=[],[]
    if before_id is not None:
        clauses.append("(m.chat_id=? AND m.id<?)")
        params.extend((chat["id"],before_id))
    if scopes:
        clauses.append("(m.chat_id<>? AND m.recall_scope IN ("+",".join("?" for _ in scopes)+
                       ") AND m.chat_id IN (SELECT id FROM chats WHERE project_id IS ?))")
        params.extend([chat["id"],*scopes,chat.get("project_id")])
    return ("("+" OR ".join(clauses)+")",params) if clauses else ("0",[])


def recall_lines(records, terms, budget=RECALL_CHARS):
    from .dialogue import strip_model_echo
    lines = []
    for item in records:
        # Dates and opaque record IDs allow checking the original conversation;
        # don't include a mutable chat title which may disclose a different scope.
        date = datetime.fromtimestamp(item["created"]).strftime("%Y-%m-%d")
        speaker = "Пользователь" if item["role"] == "user" else item["persona_name"] or "Ассистент"
        label = f"- [{date}; {speaker[:40]}; запись {item['id']}] "
        if budget < len(label) + 40:
            break
        content = strip_model_echo(item["content"]) if item["role"] == "assistant" else item["content"]
        line = label + excerpt(content, terms, min(EXCERPT_CHARS, budget - len(label) - 1))
        lines.append(line)
        budget -= len(line) + 1
    return lines
