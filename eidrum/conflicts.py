"""Conservative version conflict checks. Never rewrite source history."""
import re
from .recall import keywords, relevance
from .timeline import normalize_key, split_remember, date_label

CONFLICT_CHARS=550
MAX_WATCH=5
MAX_REVISIONS=4


def migrate_conflict_schema(db):
    columns={row["name"] for row in db.execute("PRAGMA table_info(messages)")}
    if "memory_conflicts" not in columns:
        db.execute("ALTER TABLE messages ADD COLUMN memory_conflicts TEXT NOT NULL DEFAULT '[]'")


def _normalized(text):
    return " ".join(text.casefold().split())


def _contains(text,value):
    return bool(re.search(r"(?<!\w)"+re.escape(_normalized(value))+r"(?!\w)",_normalized(text)))


def _value(content,key):
    # Explicit keyed values are normally stored verbatim. Recognize only the
    # built-in prefixes for the same key; don't guess arbitrary descriptions.
    labels={"имя":"имя пользователя","место проживания":"место проживания","основной компьютер":"основной компьютер"}
    if ":" in content:
        prefix,value=content.split(":",1)
        if _normalized(prefix) in (key,labels.get(key,key)):
            return value.strip()
    return content.strip()


def revision_watch(store,chat,terms):
    if not terms or chat.get("memory_mode")=="off":
        return []
    visible=store.memories_for_chat(chat)
    # Match the associative-memory precedence: project then personal, within
    # a key. Do not treat alternative scopes as conflicting facts.
    winners={}
    for f in visible:
        key=f["fact_key"]
        if not key:
            continue
        old=winners.get(key)
        if old is None or (f["project_id"] is not None,f["persona_id"] is not None)>(
                old["project_id"] is not None,old["persona_id"] is not None):
            winners[key]=f
    relevant=[f for f in winners.values() if relevance(f["fact_key"]+" "+f["content"],terms)>0]
    relevant.sort(key=lambda f:(-relevance(f["fact_key"],terms),-relevance(f["content"],terms),-f["updated"]))
    watched=[]
    with store.connect() as db:
        for fact in relevant[:MAX_WATCH]:
            current=_value(fact["content"],fact["fact_key"])
            if not 1<=len(current)<=120:
                continue
            rows=db.execute("""SELECT id,content,valid_until,source_chat FROM memory_revisions
                WHERE memory_id=? AND fact_key=? ORDER BY valid_until DESC LIMIT ?""",
                (fact["id"],fact["fact_key"],MAX_REVISIONS)).fetchall()
            for row in rows:
                old=_value(row["content"],fact["fact_key"])
                if not 4<=len(old)<=120 or not re.search(r"[^\W\d_]",old):
                    continue
                # A more specific current value may contain the older value
                # intact; that alone is not a contradiction.
                if _contains(current,old) or _contains(old,current):
                    continue
                watched.append({"fact_id":fact["id"],"key":fact["fact_key"],"revision_id":row["id"],
                                "old":old,"current":current,"valid_until":row["valid_until"],
                                "source_chat":row["source_chat"]})
    return watched


def correction_candidate(store,chat,prompt):
    """Only explicit correction to a known key in the current write scope.

    Never save automatically; the existing optimistic proposal workflow
    protects against concurrent revisions. Ordinary code assignments aren't
    interpreted as memory commands.
    """
    match=re.fullmatch(r"(?:поправка\s*[:—-]|исправление\s*[:—-]|теперь\s+)\s*(.+)",prompt.strip(),re.I)
    if not match or re.search(r"[?\n\x60]",match[1]):
        return None
    try:
        key,value=split_remember(match[1])
    except ValueError:
        return None
    if not key or not 1<=len(value)<=180:
        return None
    try:
        persona_id,_=store.memory_write_scope(chat)
    except ValueError:
        return None
    for fact in store.memories_for_chat(chat):
        if (fact["fact_key"]==normalize_key(key) and fact["persona_id"]==persona_id
                and fact["project_id"]==chat.get("project_id")):
            if _normalized(_value(fact["content"],key))==_normalized(value):
                return None
            return value,fact["category"],key
    return None


def conflict_lines(watches,evidence,budget=CONFLICT_CHARS):
    """Detect exact former values in the *actual* selected context, not all history.

    Evidence items have the rendered text and a source label/optional chat ref.
    A match is a possible stale mention, NOT a proof of an incorrect claim.
    """
    lines=[]; refs=[]; seen=set()
    for entry in watches:
        if entry["fact_id"] in seen:
            continue
        key_terms=keywords(entry["key"])
        technical=bool(re.search(r"[A-Za-zА-Яа-яЁё]",entry["old"]) and re.search(r"\d",entry["old"]))
        matching=[]
        for item in evidence:
            if not _contains(item["text"],entry["old"]) or _contains(item["text"],entry["current"]):
                continue
            if (not technical and not relevance(item["text"],key_terms) and not
                    (entry["source_chat"] and entry["source_chat"]==item.get("chat_id"))):
                continue
            if item["label"] not in [x["label"] for x in matching]:
                matching.append(item)
            if len(matching)>=3:
                break
        if not matching:
            continue
        sources=", ".join(item["label"] for item in matching)
        line=(f"- Факт #{entry['fact_id']} «{entry['key']}»: прежнее «{entry['old']}» (до {date_label(entry['valid_until'])}); "
              f"действующее «{entry['current']}». Прежнее встречается: {sources}.")
        if len(line)+1>budget:
            continue
        lines.append(line);budget-=len(line)+1;seen.add(entry["fact_id"])
        refs.append({k:entry[k] for k in ("fact_id","key","revision_id","old","current")}|{
            "sources":[{k:v for k,v in item.items() if k!="text"} for item in matching]})
        if len(refs)>=3:
            break
    return lines,refs
