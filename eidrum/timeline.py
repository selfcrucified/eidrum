"""Versioned facts and conservative temporal query helpers."""
import re
from datetime import datetime, timedelta

KEY_LIMIT = 80
HISTORY_CHARS = 1000


def normalize_key(value):
    if not isinstance(value, str):
        raise ValueError("Ключ факта должен быть текстом")
    key = " ".join(value.casefold().split())
    if len(key) > KEY_LIMIT or any(ord(c) < 32 for c in key):
        raise ValueError("Ключ факта не должен превышать 80 символов")
    return key


def split_remember(text):
    """Only explicit 'topic = value' assigns/replaces a stable single-value fact."""
    match = re.fullmatch(r"([^=\n]{1,80})\s+=\s+(.+)", text.strip(), re.DOTALL)
    if not match:
        return "", text.strip()
    key, value = normalize_key(match[1]), match[2].strip()
    if not key or not value:
        raise ValueError("Укажи ключ и новое значение")
    return key, value


def migrate_timeline_schema(db):
    columns = {row["name"] for row in db.execute("PRAGMA table_info(memories)")}
    for name, declaration in (
        ("fact_key", "TEXT NOT NULL DEFAULT ''"), ("valid_from", "REAL NOT NULL DEFAULT 0"),
        ("retired_at", "REAL"), ("source_chat", "TEXT"), ("version_no", "INTEGER NOT NULL DEFAULT 1")):
        if name not in columns:
            db.execute(f"ALTER TABLE memories ADD COLUMN {name} {declaration}")
            if name == "valid_from":
                # Previously edited facts have no recoverable older version.
                db.execute("UPDATE memories SET valid_from=updated")
    columns = {row["name"] for row in db.execute("PRAGMA table_info(memory_suggestions)")}
    for name, declaration in (("fact_key", "TEXT NOT NULL DEFAULT ''"),
                              ("target_id", "INTEGER"), ("target_version", "INTEGER")):
        if name not in columns:
            db.execute(f"ALTER TABLE memory_suggestions ADD COLUMN {name} {declaration}")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS memory_revisions (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          memory_id INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
          content TEXT NOT NULL, category TEXT NOT NULL, fact_key TEXT NOT NULL,
          valid_from REAL NOT NULL, valid_until REAL NOT NULL, source_chat TEXT,
          reason TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS revisions_memory_time ON memory_revisions(memory_id,valid_until DESC);
    """)
    # Pre-project installations need the old uniqueness rule until project
    # migration upgrades it. Never recreate the narrower rule on a project DB.
    columns = {row["name"] for row in db.execute("PRAGMA table_info(memories)")}
    if "project_id" not in columns:
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS memory_active_key
          ON memories(ifnull(persona_id,0),fact_key)
          WHERE fact_key<>'' AND retired_at IS NULL""")


def snapshot_version(db, row, end, reason):
    db.execute("""INSERT INTO memory_revisions(memory_id,content,category,fact_key,valid_from,valid_until,source_chat,reason)
                  VALUES(?,?,?,?,?,?,?,?)""",
               (row["id"], row["content"], row["category"], row["fact_key"], row["valid_from"],
                end, row["source_chat"], reason))


def date_label(timestamp, with_time=False):
    return datetime.fromtimestamp(timestamp).strftime("%d.%m.%Y %H:%M" if with_time else "%d.%m.%Y")


def temporal_query(prompt):
    """Interpret explicit historical intent and a narrowly specified date."""
    date_pattern = r"(\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})\b"
    match = re.search(r"\b(?:по состоянию на|на дату)\s+" + date_pattern, prompt, re.IGNORECASE)
    if not match and re.search(r"\b(?:был[аио]?|жил[аи]?|раньше|имел[аи]?|прежн\w*)\b", prompt, re.IGNORECASE):
        match = re.search(r"\bна\s+" + date_pattern, prompt, re.IGNORECASE)
    if match:
        try:
            date = datetime.strptime(match[1], "%d.%m.%Y" if "." in match[1] else "%Y-%m-%d")
            return True, (date + timedelta(days=1)).timestamp() - .000001
        except (ValueError, OverflowError, OSError):
            pass
    historical = bool(re.search(
        r"\b(раньше|прежде|бывш\w*|прежн\w*|устаревш\w*|до этого|на тот момент|"
        r"истори[яию] (?:факт\w*|изменени\w*|памяти)|что изменилось|как было|"
        r"что менялось|предыдущ\w* верси\w*)\b", prompt, re.IGNORECASE))
    return historical, None


def timeline_terms(terms):
    ignore = ("раньш", "преж", "бывш", "устар", "истори", "измен", "предыдущ",
              "верси", "состояни", "факт", "менял", "дат", "памят")
    return [t for t in terms if not t.startswith(ignore) and not t.isdecimal()]


def timeline_lines(records, terms, budget=HISTORY_CHARS, *, sources=None):
    from .recall import excerpt
    lines = []
    for row in records:
        scope = "Общая" if row["persona_id"] is None else "Личная"
        if row.get("project_id") is not None:
            scope += " · проект"
        start = date_label(row["valid_from"], True)
        end = date_label(row["valid_until"], True) if row["valid_until"] is not None else "сейчас"
        key = (" · " + row["fact_key"][:80]) if row["fact_key"] else ""
        label = f"- [{scope}{key} · {start} — {end}; {'архив' if row['valid_until'] is not None else 'актуально'}] "
        if budget < len(label) + 35:
            break
        line = label + excerpt(row["content"], terms, min(520, budget - len(label) - 1))
        lines.append(line)
        if sources is not None:
            sources.append({"fact_id": row["memory_id"]})
        budget -= len(line) + 1
    return lines
