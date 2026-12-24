"""Bounded, source-grounded chronology. Episode labels are heuristics, not facts."""
import re
from datetime import datetime

from .recall import archive_access, excerpt, keywords, relevance, resume_intent
from .links import anchors

EPISODE_CHARS = 1050
EPISODE_LIMIT = 5
SEED_LIMIT = 4
NEIGHBORS = 8
SOURCE_CHARS = 6000
SEMANTIC_SEEDS = 2
SEMANTIC_MIN = 0.55
CHECKPOINT_KINDS = {"next_step", "blocker"}

_PATTERNS = tuple((kind, re.compile(pattern, re.I)) for kind, pattern in (
    ("next_step", r"\b(?:осталось|следующ(?:ий|ая|ее) (?:шаг|этап|задача|действие)|дальше нужно|предстоит|точка остановки|next step|remaining work|still need(?:s)? to)\b|\bдальше(?:\*{1,2})?\s*[:—-]"),
    ("blocker", r"\b(?:блокер|заблокировано|приостановлено|работа остановлена|не могу продолжить|blocked|paused)\b"),
    ("decision", r"\b(?:решил[аи]?|выбрал[аи]?|утвердил[аи]?|переименовываем|decided|chose)\b"),
    ("failure", r"\b(?:ошибка|не работает|не помогло|не получилось|не заработало|failed|failure|error)\b"),
    ("outcome", r"\b(?:заработало|исправлено|готово|помогло|получилось|сделано|завершено|выполнено|(?:ci|тесты|сборка)\s+(?:успешно\s+)?прош(?:[её]л|ла|ли|ло)|completed|fixed|succeeded)\b"),
    ("action", r"\b(?:запустил[аи]?|установил[аи]?|обновил[аи]?|started|installed|updated)\b"),
))
_INTENT = re.compile(
    r"\b(?:хронологи\w*|ход событий|цепочк\w* событий|истори[яию] (?:работ\w*|проект\w*|событи\w*)|"
    r"что (?:мы )?(?:решили|сделали|пробовали|предприняли|пошло не так)|"
    r"чем (?:вс[её] )?(?:закончилось|кончилось)|что (?:в итоге|получилось|было дальше)|"
    r"какой (?:был )?результат|решени\w* и результат\w*|timeline|chronology|"
    r"what (?:did we decide|happened next|was the outcome)|how did (?:it|that) end)\b", re.I)
_INTENT_WORD = re.compile(r"^(?:хронолог|истори|событи|цепоч|проект(?:а|у|ом|е|ы|ов|ам|ами|ах)?$|работ(?:а|у|ы|е|ой|ам|ами|ах)?$|project$|решил|решени|сделал|пробовал|"
                          r"предприн|законч|кончил|получил|итог|результат|пошло|состояни|дат|outcome|timeline|chronology|"
                          r"decide|happened|next$|end$|остал|следующ|шаг(?:а|у|ом|е|и|ов|ам|ами|ах)?$|этап(?:а|у|ом|е|ы|ов|ам|ами|ах)?$|продолж|возобнов|додела|resume$|step$|remaining$|work$|пили$|газуй$|задач|task$)", re.I)
_LABELS = {"decision": "решение", "action": "действие", "failure": "сбой", "outcome": "результат",
           "next_step": "намеченный шаг", "blocker": "сообщённый блокер"}
_FIELDS = ("m.id,m.chat_id,m.role,m.created,m.persona_name,m.recall_scope,"
           "substr(m.content,1,6000) AS content")


def migrate_episode_schema(db):
    columns = {row["name"] for row in db.execute("PRAGMA table_info(messages)")}
    if "episode_sources" not in columns:
        db.execute("ALTER TABLE messages ADD COLUMN episode_sources TEXT NOT NULL DEFAULT '[]'")


def _classification(content, prefer_checkpoint=False):
    # Questions and conditional phrases are not reported events.
    events = []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n", content[:SOURCE_CHARS]):
        if "?" in sentence or re.match(r"\s*(?:если|допустим|предположим|if|suppose)\b", sentence, re.I):
            continue
        for kind, pattern in _PATTERNS:
            match = pattern.search(sentence)
            if match and not re.search(r"\b(?:не|not|never)\s+$", sentence[:match.start()], re.I):
                events.append((kind, sentence, match.group()))
                break
    if prefer_checkpoint:
        statuses = [event for event in events if event[0] in CHECKPOINT_KINDS]
        if statuses:
            return statuses[-1]
    return events[0] if events else None


def classify(content):
    event = _classification(content)
    return event[0] if event else None


def episode_intent(prompt):
    return bool(_INTENT.search(prompt[:2000]))


# Format clauses are not topics. Keep nouns/identifiers outside those
# clauses (e.g. "Продолжи код EIDRUM"), and keep actual topic names inside
# a format clause ("назови только код этапа EIDRUM").
_FORMAT_CLAUSE = re.compile(
    r"^(?:ответь|назови|скажи|напиши|укажи|выведи|answer|return|reply|name|give)\s+"
    r"(?:(?:мне|me)\s+)?(?:только|строго|кратко|одним|одной|без|код(?:ом)?|номер(?:ом)?|идентификатор(?:ом)?|only|just|with|code|number|identifier)\b", re.I)
_FORMAT_WORD = re.compile(
    r"^(?:ответ\w*|назови|скажи|напиши|укажи|выведи|только|строго|кратко|"
    r"один|одна|одно|одним|одной|одного|одну|одном|без|код(?:а|у|ом|е|ы|ов)?|номер\w*|идентификатор\w*|"
    r"поясн\w*|объясн\w*|слов\w*|текст\w*|строк\w*|формат\w*|"
    r"answer|return|reply|name|give|only|just|code|identifier|number|word|words|"
    r"without|explanation|briefly|one|single|line|format)$", re.I)


def episode_terms(prompt):
    """Avoid selecting an unrelated chat because of intent or output format."""
    if resume_intent(prompt):
        # Split only at clause boundaries; named topics in the actual request
        # are not discarded simply because they contain a common word.
        parts = re.split(r"[!?;\n]+|(?<=\.)\s+|,\s+(?=(?:ответь|назови|скажи|напиши|укажи|выведи)\b)", prompt, flags=re.I)
        filtered = []
        for part in parts:
            part = part.strip()
            if _FORMAT_CLAUSE.match(part):
                filtered.extend(t for t in keywords(part) if not _FORMAT_WORD.fullmatch(t))
            else:
                # The English resume idiom has two words that otherwise
                # look like lexical topics.
                part = re.sub(r"\bwhere did we leave off\b", "", part, flags=re.I)
                filtered.extend(keywords(part))
        tokens = sorted(dict.fromkeys(filtered), key=lambda t: -len(t))[:12]
    else:
        tokens = keywords(prompt)
    return [t for t in tokens if not t.isdecimal() and not _INTENT_WORD.search(t)]


def _classified(rows, prefer_checkpoint=False):
    result = []
    for row in rows:
        item = dict(row)
        event = _classification(item["content"], prefer_checkpoint)
        if event:
            kind, sentence, marker = event
            item.update(kind=kind, event_sentence=sentence, event_marker=marker,
                        related_decision_id=None, relation=None, anchor=None)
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


def recall_episodes(store, chat, prompt, before_id=None, *, has_recent=False, as_of=None, semantic_records=()):
    """Search old topical turns, then inspect small scoped windows around them.

    Other chats must pass archive_access for both seed and every neighbor.
    Cross-chat candidates require a shared explicit event anchor; semantic
    similarity alone is not evidence that two events are causally related.
    """
    if chat.get("memory_mode") == "off":
        return []
    terms = episode_terms(prompt)
    resuming = resume_intent(prompt)
    where, params = _visible(chat, before_id, as_of)
    if where == "0":
        return []
    # Reuse the indexed lexical archive; narrow intent words are not the topic.
    if terms:
        direct = store.recall_messages(chat, terms, before_id, SEED_LIMIT * 2, as_of=as_of, prefer_recent=resuming)
        lexical_ids = [r["id"] for r in direct if relevance(r["content"], terms)
                       and (as_of is None or r["created"] <= as_of)]
        # Only actual scored hits are eligible, not automatically appended neighbors.
        semantic_ids = list(dict.fromkeys(r["id"] for r in semantic_records
                            if r.get("semantic_score", 0) >= SEMANTIC_MIN
                            and (as_of is None or r["created"] <= as_of)))[:SEMANTIC_SEEDS]
        seed_ids = list(dict.fromkeys(lexical_ids[:SEED_LIMIT-SEMANTIC_SEEDS] + semantic_ids + lexical_ids))[:SEED_LIMIT]
    else:
        seed_ids, semantic_ids = [], []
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
            for item in _classified(neighbors, prefer_checkpoint=resuming):
                candidates[item["id"]] = item
    if not candidates:
        return []
    rows = list(candidates.values())
    def nearby(a, b):
        return any(a["id"] in pos and b["id"] in pos and
                   0 < pos[b["id"]] - pos[a["id"]] <= NEIGHBORS for pos in windows.values())
    _link(rows, nearby)
    def topic_score(row):
        # Semantic evidence is weaker than an actual lexical match. For an
        # explicit continuation, a nearby stated next step may omit the topic.
        if not terms:
            return 0
        score = relevance(row["content"], terms)
        if score:
            return score
        if row["id"] in semantic_ids:
            return 1
        if resuming and row["kind"] in CHECKPOINT_KINDS and any(
                row["id"] in pos and abs(pos[row["id"]] - pos[seed_id]) <= 2
                for seed_id, pos in windows.items()):
            return 1
        return 0
    if terms:
        for row in rows:
            decision = candidates.get(row["related_decision_id"])
            if decision and (not topic_score(decision) or
                    (not topic_score(row) and not any(
                        decision["id"] in pos and row["id"] in pos and
                        0 < pos[row["id"]] - pos[decision["id"]] <= 3
                        for pos in windows.values()))):
                row.update(related_decision_id=None, relation=None)
        _cross_chat_links(rows, topic_score)
    # Prefer topical sources; for continuation, keep latest reported state ahead
    # of older plans. A historical checkpoint is not a verified current task.
    by_id = candidates
    def score(row):
        direct_score = topic_score(row)
        decision = by_id.get(row["related_decision_id"])
        linked_score = topic_score(decision) if decision else 0
        relevant = max(direct_score, linked_score)
        if resuming:
            return (bool(relevant), row["created"], row["id"], relevant)
        return (relevant, bool(decision), row["created"], row["id"])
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


def _cross_chat_links(rows, topic_score):
    """One unique earlier candidate sharing an explicit topic anchor.

    A generic single name (e.g. EIDRUM) isn't enough: require a literal
    multiword/technical identifier, or a second exact distinctive anchor.
    """
    def keys(row):
        return {key: (display, rank) for key, display, rank in anchors(row["event_sentence"]) if rank >= 4}
    evidence = {row["id"]: keys(row) for row in rows if topic_score(row)}
    decisions = [row for row in rows if row["kind"] == "decision" and row["id"] in evidence]
    for row in rows:
        if row["kind"] not in ("outcome", "failure") or row["related_decision_id"] is not None or row["id"] not in evidence:
            continue
        matches = []
        for decision in decisions:
            if (decision["chat_id"] == row["chat_id"] or decision["recall_scope"] != row["recall_scope"]
                    or _time(decision) >= _time(row)):
                continue
            shared = evidence[row["id"]].keys() & evidence[decision["id"]].keys()
            strong = [key for key in shared if len(key) > 1 or any(c.isdigit() for c in key[0])]
            if not strong and len(shared) < 2:
                continue
            best = max(strong or shared, key=lambda key: (len(key), len(" ".join(key)), key))
            matches.append((decision, evidence[row["id"]][best][0]))
        # Refuse to guess between multiple distinct earlier decisions.
        if len(matches) == 1:
            decision, anchor = matches[0]
            row.update(related_decision_id=decision["id"], relation="cross_chat_anchor_candidate", anchor=anchor[:72])


def episode_lines(rows, budget=EPISODE_CHARS, *, prefer_latest=False):
    """Render exact excerpts with speaker, date, IDs and tentative links."""
    if prefer_latest and rows:
        # A long old decision must not crowd the most recent checkpoint out of
        # a tight continuation budget. Each attempt remains chronological.
        for start in range(len(rows)):
            lines, sources = episode_lines(rows[start:], budget)
            if sources and sources[-1]["message_id"] == rows[-1]["id"]:
                return lines, sources
        return [], []
    lines, sources, emitted = [], [], set()
    for row in rows:
        speaker = "Пользователь" if row["role"] == "user" else (row["persona_name"] or "Ассистент")[:35]
        date = datetime.fromtimestamp(row["created"]).strftime("%Y-%m-%d %H:%M")
        lead = f"- [{date}; {speaker}; запись #{row['id']}; {_LABELS[row['kind']]}] "
        decision = row["related_decision_id"]
        relation = row["relation"] if decision in emitted else None
        if relation == "cross_chat_anchor_candidate":
            suffix = f" (возможная связь по «{row['anchor']}» с записью #{decision} другого чата)"
        else:
            suffix = f" (возможное продолжение записи #{decision})" if decision in emitted else ""
        available = budget - len(lead) - len(suffix) - 1
        if available < 35:
            break
        quote = excerpt(row["event_sentence"], [row["event_marker"].casefold()], min(180, available))
        line = lead + quote + suffix
        lines.append(line)
        sources.append({"text": quote, "label": "запись #" + str(row["id"]),
                        "chat_id": row["chat_id"], "message_id": row["id"], "role": row["role"],
                        "kind": row["kind"], "related_decision_id": decision if decision in emitted else None,
                        "relation": relation, "anchor": row["anchor"] if relation == "cross_chat_anchor_candidate" else None})
        emitted.add(row["id"])
        budget -= len(line) + 1
    return lines, sources
