"""Bounded, source-grounded chronology. Episode labels are heuristics, not facts."""
import re
from datetime import datetime

from .recall import archive_access, excerpt, keywords, relevance

EPISODE_CHARS = 1050
EPISODE_LIMIT = 5
SEED_LIMIT = 4
NEIGHBORS = 8
SOURCE_CHARS = 6000

_PATTERNS = tuple((kind, re.compile(pattern, re.I)) for kind, pattern in (
    ("decision", r"\b(?:решил[аи]?|выбрал[аи]?|утвердил[аи]?|переименовываем|decided|chose)\b"),
    ("failure", r"\b(?:ошибка|не работает|не помогло|не получилось|не заработало|failed|failure|error)\b"),
    ("outcome", r"\b(?:заработало|исправлено|готово|помогло|получилось|completed|fixed|succeeded)\b"),
    ("action", r"\b(?:запустил[аи]?|установил[аи]?|обновил[аи]?|started|installed|updated)\b"),
))
_INTENT = re.compile(
    r"\b(?:хронологи\w*|ход событий|цепочк\w* событий|истори[яию] (?:работ\w*|проект\w*|событи\w*)|"
    r"что (?:мы )?(?:решили|сделали|пробовали|предприняли|пошло не так)|"
    r"чем (?:вс[её] )?(?:закончилось|кончилось)|что (?:в итоге|получилось|было дальше)|"
    r"какой (?:был )?результат|решени\w* и результат\w*|timeline|chronology|"
    r"what (?:did we decide|happened next|was the outcome)|how did (?:it|that) end)\b", re.I)
_INTENT_WORD = re.compile(r"^(?:хронолог|истори|событи|цепоч|проект$|работ$|решил|решени|сделал|пробовал|"
                          r"предприн|законч|кончил|получил|итог|результат|пошло|состояни|дат|outcome|timeline|chronology|"
                          r"decide|happened|next$|end$)", re.I)
_LABELS = {"decision": "решение", "action": "действие", "failure": "сбой", "outcome": "результат"}
_FIELDS = ("m.id,m.chat_id,m.role,m.created,m.persona_name,m.recall_scope,"
           "substr(m.content,1,6000) AS content")


def migrate_episode_schema(db):
    columns = {row["name"] for row in db.execute("PRAGMA table_info(messages)")}
    if "episode_sources" not in columns:
        db.execute("ALTER TABLE messages ADD COLUMN episode_sources TEXT NOT NULL DEFAULT '[]'")


def _classification(content):
    # Questions and conditional phrases are not reported events.
    for sentence in re.split(r"(?<=[.!?;])\s+|\n", content[:SOURCE_CHARS]):
        if "?" in sentence or re.match(r"\s*(?:если|допустим|предположим|if|suppose)\b", sentence, re.I):
            continue
        for kind, pattern in _PATTERNS:
            match = pattern.search(sentence)
            if match and not re.search(r"\b(?:не|not|never)\s+$", sentence[:match.start()], re.I):
                return kind, sentence, match.group()
    return None


def classify(content):
    event = _classification(content)
    return event[0] if event else None


def episode_intent(prompt):
    return bool(_INTENT.search(prompt[:2000]))


def episode_terms(prompt):
    """Avoid selecting an unrelated chat just because it has the word 'result'."""
    return [t for t in keywords(prompt) if not t.isdecimal() and not _INTENT_WORD.search(t)]


def _classified(rows):
    result = []
    for row in rows:
        item = dict(row)
        event = _classification(item["content"])
        if event:
            kind, sentence, marker = event
            item.update(kind=kind, event_sentence=sentence, event_marker=marker,
                        related_decision_id=None, relation=None)
            result.append(item)
    return result


def _time(row):
    return row["created"], row["id"]


def _link(rows, related):
    """Only a nearby preceding decision in the same scope is a candidate."""
    for row in rows:
        if row["kind"] not in ("outcome", "failure"):
            continue
        prior = [candidate for candidate in rows if candidate["kind"] == "decision"
                 and candidate["chat_id"] == row["chat_id"]
                 and candidate["recall_scope"] == row["recall_scope"]
                 and _time(candidate) < _time(row) and related(candidate, row)]
        if prior:
            row["related_decision_id"] = max(prior, key=_time)["id"]
            row["relation"] = "chronological_candidate"


def _visible(chat, before_id, as_of):
    where, params = archive_access(chat, before_id)
    if as_of is not None:
        where += " AND m.created<=?"
        params.append(as_of)
    return where, params


def episodes(store, chat, before_id=None, limit=100):
    """Inspect at most 500 recent eligible source records, without a full regex scan."""
    if chat.get("memory_mode") == "off":
        return []
    where, params = _visible(chat, before_id, None)
    limit = max(1, min(int(limit), 500))
    with store.connect() as db:
        rows = db.execute("SELECT " + _FIELDS + " FROM messages m WHERE " + where
                          + " ORDER BY m.id DESC LIMIT 500", params).fetchall()
    rows = sorted(rows, key=_time)
    positions = {row["id"]: i for i, row in enumerate(rows)}
    result = _classified(rows)[-limit:]
    _link(result, lambda a, b: positions[b["id"]] - positions[a["id"]] <= NEIGHBORS)
    return result


def recall_episodes(store, chat, prompt, before_id=None, *, has_recent=False, as_of=None):
    """Search old topical turns, then inspect small scoped windows around them.

    Other chats must pass archive_access for both seed and every neighbor.
    Link only within a common source window, never across unrelated chats.
    """
    if chat.get("memory_mode") == "off":
        return []
    terms = episode_terms(prompt)
    where, params = _visible(chat, before_id, as_of)
    if where == "0":
        return []
    # Reuse the indexed lexical archive; narrow intent words are not the topic.
    if terms:
        direct = store.recall_messages(chat, terms, before_id, SEED_LIMIT * 2, as_of=as_of)
        seed_ids = [r["id"] for r in direct if relevance(r["content"], terms)
                    and (as_of is None or r["created"] <= as_of)][:SEED_LIMIT]
    else:
        seed_ids = []
    candidates, windows = {}, {}
    with store.connect() as db:
        db.execute("BEGIN")
        if not terms:
            # In an ongoing chat, a context-free chronology stays in that chat.
            # In a new chat it uses only the latest accessible source chat.
            extra = " AND m.chat_id=?" if has_recent else ""
            latest = db.execute("SELECT m.id FROM messages m WHERE " + where + extra
                                + " ORDER BY m.id DESC LIMIT 1",
                                [*params, *([chat["id"]] if has_recent else [])]).fetchone()
            if latest:
                seed_ids = [latest["id"]]
        for seed_id in seed_ids:
            seed = db.execute("SELECT " + _FIELDS + " FROM messages m WHERE m.id=? AND " + where,
                              [seed_id, *params]).fetchone()
            if not seed:
                continue
            neighbors = [seed]
            for operator, direction in (("<", "DESC"), (">", "ASC")):
                neighbors.extend(db.execute("SELECT " + _FIELDS + " FROM messages m WHERE m.chat_id=?"
                    " AND m.id" + operator + "? AND " + where + " ORDER BY m.id " + direction + " LIMIT ?",
                    [seed["chat_id"], seed_id, *params, NEIGHBORS]).fetchall())
            neighbors = sorted(neighbors, key=_time)
            windows[seed_id] = {r["id"]: i for i, r in enumerate(neighbors)}
            for item in _classified(neighbors):
                candidates[item["id"]] = item
    if not candidates:
        return []
    rows = list(candidates.values())
    def nearby(a, b):
        return any(a["id"] in pos and b["id"] in pos and
                   0 < pos[b["id"]] - pos[a["id"]] <= NEIGHBORS for pos in windows.values())
    _link(rows, nearby)
    if terms:
        for row in rows:
            decision = candidates.get(row["related_decision_id"])
            if decision and (not relevance(decision["content"], terms) or
                    (not relevance(row["content"], terms) and not any(
                        decision["id"] in pos and row["id"] in pos and
                        0 < pos[row["id"]] - pos[decision["id"]] <= 3
                        for pos in windows.values()))):
                row.update(related_decision_id=None, relation=None)
    # Prefer topic matches, then their reported outcomes/actions. No inference
    # of causation: the source IDs and the tentative chronological link suffice.
    by_id = candidates
    def score(row):
        direct_score = relevance(row["content"], terms)
        decision = by_id.get(row["related_decision_id"])
        linked_score = relevance(decision["content"], terms) if decision else 0
        return (max(direct_score, linked_score), bool(decision), row["created"], row["id"])
    selected = {}
    for row in sorted(rows, key=score, reverse=True):
        decision = by_id.get(row["related_decision_id"])
        if terms and not score(row)[0]:
            # Unrelated milestones near a raw hit can be different tasks.
            continue
        needed = [item for item in (decision, row) if item and item["id"] not in selected]
        if len(selected) + len(needed) <= EPISODE_LIMIT:
            selected.update((item["id"], item) for item in needed)
        if len(selected) == EPISODE_LIMIT:
            break
    return sorted(selected.values(), key=_time)


def episode_lines(rows, budget=EPISODE_CHARS):
    """Render exact excerpts with speaker, date, IDs and tentative links."""
    lines, sources, emitted = [], [], set()
    for row in rows:
        speaker = "Пользователь" if row["role"] == "user" else (row["persona_name"] or "Ассистент")[:35]
        date = datetime.fromtimestamp(row["created"]).strftime("%Y-%m-%d %H:%M")
        lead = f"- [{date}; {speaker}; запись #{row['id']}; {_LABELS[row['kind']]}] "
        decision = row["related_decision_id"]
        suffix = f" (возможное продолжение записи #{decision})" if decision in emitted else ""
        available = budget - len(lead) - len(suffix) - 1
        if available < 35:
            break
        quote = excerpt(row["event_sentence"], [row["event_marker"].casefold()], min(180, available))
        line = lead + quote + suffix
        lines.append(line)
        sources.append({"text": quote, "label": "запись #" + str(row["id"]),
                        "chat_id": row["chat_id"], "message_id": row["id"],
                        "kind": row["kind"], "related_decision_id": decision if decision in emitted else None})
        emitted.add(row["id"])
        budget -= len(line) + 1
    return lines, sources
