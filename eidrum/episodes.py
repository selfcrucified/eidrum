"""Source-grounded, CPU-only episode classification and chronological retrieval."""
import re
from .recall import archive_access

_PATTERNS = (
    ("decision", r"\b(?:решил[аи]?|решили|выбрали|утвердили|переименовываем|decided|chose)\b"),
    ("failure", r"\b(?:ошибка|не работает|не помогло|failed|failure|error)\b"),
    ("outcome", r"\b(?:заработало|исправлено|готово|помогло|completed|fixed|succeeded)\b"),
    ("action", r"\b(?:запустили|установили|обновили|started|installed|updated)\b"),
)

def classify(content):
    for kind, pattern in _PATTERNS:
        if re.search(pattern, content, re.IGNORECASE):
            return kind
    return None

def episodes(store, chat, before_id=None, limit=100):
    """Return bounded source records, never inferred causal claims."""
    where, params = archive_access(chat, before_id)
    limit = max(1, min(int(limit), 500))
    with store.connect() as db:
        db.create_function("episode_kind", 1, classify, deterministic=True)
        rows = db.execute(
            "SELECT m.id,m.chat_id,m.role,m.content,m.created,"
            "episode_kind(m.content) AS kind FROM messages m WHERE "
            + where + " AND episode_kind(m.content) IS NOT NULL"
            " ORDER BY m.created DESC,m.id DESC LIMIT ?", [*params, limit]
        ).fetchall()
    result = []
    decisions = {}
    for row in reversed(rows):
        item = dict(row)
        item["related_decision_id"] = None
        if item["kind"] == "decision":
            decisions[item["chat_id"]] = item["id"]
        elif item["kind"] in ("outcome", "failure"):
            item["related_decision_id"] = decisions.get(item["chat_id"])
        item["relation"] = ("chronological_candidate" if item["related_decision_id"]
                            is not None else None)
        result.append(item)
    return result
