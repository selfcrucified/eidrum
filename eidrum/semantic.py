"""Optional, local semantic index for chat episodes and saved facts.

Only derived vectors are rebuilt. Sources remain in the original SQLite tables.
"""
import hashlib
import heapq
import math
import struct
import threading
import time

from .background import IdlePolicy, BackgroundDeferred, memory_pressure
from .documents import DOCUMENT_JOIN, DOCUMENT_FIELDS, DOCUMENT_LIMIT, document_access, diversify

CHUNK_SIZE = 520
OVERLAP = 100
BATCH_SIZE = 6
MIN_SIMILARITY = 0.35
VERSION = "eidrum-semantic-v3-fact-metadata"
SCHEMA = """
CREATE TABLE IF NOT EXISTS semantic_settings (
    id INTEGER PRIMARY KEY CHECK(id=1), model TEXT NOT NULL DEFAULT '',
    model_key TEXT NOT NULL DEFAULT ''
);
INSERT OR IGNORE INTO semantic_settings(id) VALUES(1);
CREATE TABLE IF NOT EXISTS semantic_sources (
    kind TEXT NOT NULL CHECK(kind IN ('message','fact')),
    source_id INTEGER NOT NULL, next_offset INTEGER NOT NULL, complete INTEGER NOT NULL,
    PRIMARY KEY(kind,source_id)
);
CREATE TABLE IF NOT EXISTS semantic_chunks (
    kind TEXT NOT NULL, source_id INTEGER NOT NULL, offset INTEGER NOT NULL,
    size INTEGER NOT NULL, dimensions INTEGER NOT NULL, vector BLOB NOT NULL,
    PRIMARY KEY(kind,source_id,offset),
    FOREIGN KEY(kind,source_id) REFERENCES semantic_sources(kind,source_id) ON DELETE CASCADE
);
"""


def embedding_input(model, text, kind):
    """Apply model-specific asymmetric retrieval prompts to documents and queries."""
    name = model.casefold()
    if kind not in {"query", "document"}:
        raise ValueError("Invalid semantic embedding input kind")
    if "embeddinggemma" in name:
        prefix = "task: search result | query: " if kind == "query" else "title: none | text: "
    elif "nomic-embed-text" in name:
        prefix = "search_query: " if kind == "query" else "search_document: "
    elif "multilingual-e5" in name or name.startswith("e5-") or "/e5-" in name:
        prefix = "query: " if kind == "query" else "passage: "
    elif "qwen3-embedding" in name:
        prefix = ("Instruct: Given a question, retrieve passages that answer the question\nQuery: "
                  if kind == "query" else "")
    elif "mxbai-embed-large" in name:
        prefix = "Represent this sentence for searching relevant passages: "
    else:
        prefix = ""
    return prefix + text


def fact_prefix(item):
    """Make compact fact values searchable by meaning, not just value.

    Repeat the bounded label on every chunk, without modifying source text.
    """
    category = " ".join((item.get("category") or "").split())[:60]
    key = " ".join((item.get("fact_key") or "").split())[:80]
    parts = [part for part in (category if category.casefold() != "общее" else "", key) if part]
    return " | ".join(parts) + ": " if parts else ""


def migrate_semantic_schema(db):
    db.executescript(SCHEMA)
    for table, kind in (("messages", "message"), ("memories", "fact")):
        for event, operation in (("delete", "DELETE"), ("update", "UPDATE OF content")):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS semantic_{kind}_{event}
                AFTER {operation} ON {table} BEGIN
                DELETE FROM semantic_chunks WHERE kind='{kind}' AND source_id=old.id;
                DELETE FROM semantic_sources WHERE kind='{kind}' AND source_id=old.id;
            END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS semantic_fact_metadata_update
        AFTER UPDATE OF fact_key,category ON memories
        WHEN old.fact_key IS NOT new.fact_key OR old.category IS NOT new.category BEGIN
        DELETE FROM semantic_chunks WHERE kind='fact' AND source_id=old.id;
        DELETE FROM semantic_sources WHERE kind='fact' AND source_id=old.id;
    END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS semantic_fact_retirement
        AFTER UPDATE OF retired_at ON memories BEGIN
        DELETE FROM semantic_chunks WHERE kind='fact' AND source_id=old.id;
        DELETE FROM semantic_sources WHERE kind='fact' AND source_id=old.id;
    END""")


def pack_vector(values):
    """Validate, normalize and store portable little-endian float32."""
    if not isinstance(values, (list, tuple)) or not 1 <= len(values) <= 8192:
        raise ValueError("Некорректная размерность вектора")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values):
        raise ValueError("Некорректный вектор")
    values = [float(v) for v in values]
    if not all(math.isfinite(v) for v in values):
        raise ValueError("Некорректный вектор")
    norm = math.hypot(*values)
    if not math.isfinite(norm) or norm <= 0:
        raise ValueError("Пустой вектор")
    return struct.pack("<" + "f" * len(values), *(v / norm for v in values))


def ram_pressure():
    return memory_pressure()


def hybrid_records(lexical, semantic, limit):
    """Reciprocal-rank fusion; exact matches survive weak vector matches."""
    scores, records = {}, {}
    for items in (lexical, semantic):
        seen = set()
        for rank, record in enumerate(items):
            mid = record["id"]
            if mid in seen:
                continue
            seen.add(mid)
            scores[mid] = scores.get(mid, 0) + 1 / (10 + rank)
            if mid not in records:
                records[mid] = record
            elif "semantic_score" in record:
                # Preserve the full lexical source when both searches agree,
                # but do not discard evidence of a direct vector match.
                records[mid] = {**records[mid], "semantic_score": record["semantic_score"]}
    return [records[mid] for mid in sorted(scores, key=lambda mid: -scores[mid])[:limit]]


class SemanticMemory:
    def __init__(self, store, provider, inference_lock, *, autostart=True, policy=None):
        self.store = store
        self.provider = provider
        self.inference_lock = inference_lock
        self.policy = policy or IdlePolicy(set())
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.worker = None
        self.worker_lock = threading.Lock()
        self.error = ""
        self.indexing = False
        self.cooldown = 0
        self.autostart = autostart
        if autostart and self.settings()["model"]:
            self.start()

    def settings(self):
        with self.store.connect() as db:
            return dict(db.execute("SELECT model,model_key FROM semantic_settings WHERE id=1").fetchone())

    def models(self):
        try:
            return self.provider.embedding_models()
        except Exception:
            return []

    def configure(self, model):
        if model and model not in self.models():
            raise ValueError("Выбери установленную локальную модель эмбеддингов")
        with self.store.connect() as db:
            old = db.execute("SELECT model FROM semantic_settings WHERE id=1").fetchone()[0]
            if model != old:
                db.execute("DELETE FROM semantic_chunks")
                db.execute("DELETE FROM semantic_sources")
                db.execute("DELETE FROM document_vectors")
                db.execute("UPDATE semantic_settings SET model=?,model_key='' WHERE id=1", (model,))
        self.error = ""
        self.cooldown = 0
        if self.autostart and model:
            self.start()
        self.wake_event.set()

    def start(self):
        with self.worker_lock:
            if self.stop_event.is_set() or (self.worker and self.worker.is_alive()):
                return
            self.worker = threading.Thread(target=self._run, name="eidrum-semantic", daemon=True)
            self.worker.start()

    def close(self):
        self.stop_event.set()
        self.wake_event.set()
        if self.worker:
            self.worker.join(timeout=15)

    def notify(self):
        # Also starts indexing if a restored backup has semantic memory enabled.
        try:
            if self.autostart and self.settings()["model"]:
                self.start()
            self.wake_event.set()
        except Exception:
            # Notification is best-effort, never breaks a completed chat.
            pass

    def status(self):
        with self.store.connect() as db:
            config = dict(db.execute("SELECT model,model_key FROM semantic_settings WHERE id=1").fetchone())
            total = db.execute("""SELECT
                (SELECT count(*) FROM messages WHERE recall_scope>=0 AND length(trim(content))>0)
                + (SELECT count(*) FROM memories WHERE retired_at IS NULL AND length(trim(content))>0)""").fetchone()[0]
            complete = db.execute("""SELECT
                (SELECT count(*) FROM semantic_sources s JOIN messages m ON m.id=s.source_id
                 WHERE s.kind='message' AND s.complete=1 AND m.recall_scope>=0)
                + (SELECT count(*) FROM semantic_sources s JOIN memories m ON m.id=s.source_id
                   WHERE s.kind='fact' AND s.complete=1 AND m.retired_at IS NULL)""").fetchone()[0]
            eligible = "a.recall_enabled=1 AND m.recall_scope>=0"
            document_total = db.execute("SELECT count(*) FROM "+DOCUMENT_JOIN+" WHERE "+eligible).fetchone()[0]
            document_indexed = db.execute("SELECT count(*) FROM "+DOCUMENT_JOIN+" JOIN document_vectors v ON v.passage_id=p.id WHERE "+eligible).fetchone()[0]
            chunks = db.execute("SELECT count(*) FROM semantic_chunks").fetchone()[0] + document_indexed
        return {"model": config["model"], "total": total+document_total, "indexed": complete+document_indexed, "chunks": chunks,
                "document_passages":document_total,"document_indexed":document_indexed,
                "indexing": self.indexing, "error": self.error}

    def _identity(self, model):
        # A re-pulled tag must never mix vectors from different model weights.
        digest = self.provider.embedding_identity(model)
        if not digest:
            raise RuntimeError("Не удалось определить версию локальной модели эмбеддингов")
        return hashlib.sha256((VERSION + "|" + model + "|" + digest).encode()).hexdigest()

    def _prepare_key(self, model):
        key = self._identity(model)
        with self.store.connect() as db:
            row = db.execute("SELECT model,model_key FROM semantic_settings WHERE id=1").fetchone()
            if row["model"] != model:
                return None
            if row["model_key"] != key:
                db.execute("DELETE FROM semantic_chunks")
                db.execute("DELETE FROM semantic_sources")
                db.execute("DELETE FROM document_vectors")
                db.execute("UPDATE semantic_settings SET model_key=? WHERE id=1", (key,))
        return key

    def _pending(self, batch_size=BATCH_SIZE):
        with self.store.connect() as db:
            # Prefer saved facts, then newest not-yet-indexed messages. A long
            # message is chunked progressively (not silently truncated).
            facts = db.execute("""SELECT 'fact' AS kind,m.id,m.content,m.category,m.fact_key,coalesce(s.next_offset,0) AS offset
                FROM memories m LEFT JOIN semantic_sources s ON s.kind='fact' AND s.source_id=m.id
                WHERE m.retired_at IS NULL AND length(trim(m.content))>0 AND coalesce(s.complete,0)=0
                ORDER BY m.id DESC LIMIT ?""", (batch_size,)).fetchall()
            messages = db.execute("""SELECT 'message' AS kind,m.id,m.content,coalesce(s.next_offset,0) AS offset
                FROM messages m LEFT JOIN semantic_sources s ON s.kind='message' AND s.source_id=m.id
                WHERE m.recall_scope>=0 AND length(trim(m.content))>0 AND coalesce(s.complete,0)=0
                ORDER BY m.id DESC LIMIT ?""", (batch_size-len(facts),)).fetchall()
            docs = db.execute("""SELECT 'document' AS kind,p.id,p.content,0 AS offset FROM """
                + DOCUMENT_JOIN + """ LEFT JOIN document_vectors v ON v.passage_id=p.id
                WHERE a.recall_enabled=1 AND m.recall_scope>=0 AND v.passage_id IS NULL
                ORDER BY a.id DESC,p.offset LIMIT ?""",(batch_size-len(facts)-len(messages),)).fetchall()
        return [dict(row) for row in [*facts, *messages,*docs]]

    def index_batch(self, *, background=False):
        """One resumable bounded batch. Caller owns the inference lock."""
        if background: self.policy.check()
        model = self.settings()["model"]
        if not model:
            return 0
        key = self._prepare_key(model)
        if not key:
            return 0
        items = self._pending(3 if background else BATCH_SIZE)
        if not items:
            self.error = ""
            return 0
        texts, valid = [], []
        for item in items:
            offset, content = item["offset"], item["content"]
            prefix = fact_prefix(item) if item["kind"] == "fact" else ""
            capacity = CHUNK_SIZE - len(prefix)
            chunk = content if item["kind"]=="document" else content[offset:offset+capacity]
            item["chunk_size"] = len(chunk)
            if chunk.strip():
                texts.append(embedding_input(model, prefix + chunk, "document"))
                valid.append(item)
        if background: self.policy.check()
        vectors = self.provider.embed(model, texts) if texts else []
        if self.stop_event.is_set() or self._identity(model) != key:
            return 0
        if len(vectors) != len(valid):
            raise ValueError("Модель вернула неправильное количество векторов")
        packed = [pack_vector(v) for v in vectors]
        if len({len(v) for v in packed}) > 1:
            raise ValueError("Модель вернула разные размерности")
        by_source = {(item["kind"], item["id"]): vector for item, vector in zip(valid, packed)}
        with self.store.connect() as db:
            # Lock only the short validation/write phase, never the embedding call.
            db.execute("BEGIN IMMEDIATE")
            config = db.execute("SELECT model_key FROM semantic_settings WHERE id=1").fetchone()[0]
            if config != key:
                return 0
            dimensions = len(packed[0]) // 4 if packed else 0
            existing = db.execute("SELECT dimensions FROM semantic_chunks UNION ALL SELECT dimensions FROM document_vectors LIMIT 1").fetchone()
            if existing and dimensions and existing[0] != dimensions:
                raise ValueError("Размерность изменилась: переустанови модель поиска")
            saved = 0
            for item in items:
                vector = by_source.get((item["kind"], item["id"]))
                if item["kind"]=="document":
                    row = db.execute("SELECT p.content FROM "+DOCUMENT_JOIN+
                        " WHERE p.id=? AND a.recall_enabled=1 AND m.recall_scope>=0",(item["id"],)).fetchone()
                    if row and row["content"]==item["content"] and vector is not None:
                        db.execute("INSERT OR REPLACE INTO document_vectors VALUES(?,?,?)",(item["id"],dimensions,vector))
                        saved += 1
                    continue
                table = "messages" if item["kind"] == "message" else "memories"
                eligibility = " AND recall_scope>=0" if table == "messages" else " AND retired_at IS NULL"
                fields = "content,category,fact_key" if table == "memories" else "content"
                row = db.execute(f"SELECT {fields} FROM {table} WHERE id=?" + eligibility, (item["id"],)).fetchone()
                if not row or row["content"] != item["content"]:
                    continue
                if table == "memories" and any(row[field] != item[field] for field in ("category", "fact_key")):
                    continue
                start = item["offset"]
                size = item["chunk_size"]
                complete = start + size >= len(item["content"])
                next_offset = start + size if complete else start + size - OVERLAP
                db.execute("""INSERT INTO semantic_sources(kind,source_id,next_offset,complete)
                    VALUES(?,?,?,?) ON CONFLICT(kind,source_id) DO UPDATE SET
                    next_offset=excluded.next_offset,complete=excluded.complete""",
                    (item["kind"], item["id"], next_offset, int(complete)))
                if vector is not None:
                    db.execute("INSERT OR REPLACE INTO semantic_chunks VALUES(?,?,?,?,?,?)",
                               (item["kind"], item["id"], start, size, dimensions, vector))
                saved += 1
        self.error = ""
        return saved

    def _run(self):
        while not self.stop_event.is_set():
            if self.cooldown > time.monotonic():
                wait = min(3, self.cooldown-time.monotonic())
            elif ram_pressure():
                self.error = "Индексация приостановлена: мало свободной RAM."
                wait = 5
            elif not self.policy.ready():
                wait = 2
            elif not self.inference_lock.acquire(blocking=False):
                wait = 1
            else:
                try:
                    self.policy.check()
                    if self.stop_event.is_set(): break
                    self.indexing = True
                    count = self.index_batch(background=True)
                    wait = .5 if count else 5
                except BackgroundDeferred:
                    wait = 2
                except Exception:
                    self.error = "Семантическая модель недоступна; работает текстовый поиск."
                    self.cooldown = time.monotonic() + 20
                    wait = 3
                finally:
                    self.indexing = False
                    self.inference_lock.release()
            self.wake_event.wait(wait)
            self.wake_event.clear()

    @staticmethod
    def _scopes(chat):
        mode, persona = chat.get("memory_mode", "shared"), chat.get("persona_profile_id")
        if mode == "shared":
            return [0]
        if mode == "personal" and persona is not None:
            return [persona]
        if mode == "mixed" and persona is not None:
            return [0, persona]
        return []

    def _top(self, cursor, query, limit):
        """Streaming exact cosine scan; NumPy accelerates batches if installed."""
        dimensions = len(query) // 4
        try:
            import numpy as np
        except ImportError:
            np = None
        q = np.frombuffer(query, dtype="<f4") if np is not None else struct.unpack("<"+"f"*dimensions, query)
        # Keep at most one highest-scoring chunk per source, plus bounded top-k.
        best = {}
        while True:
            batch = cursor.fetchmany(256)
            if not batch:
                break
            rows = [r for r in batch if len(r["vector"]) == len(query)]
            if not rows:
                continue
            if np is not None:
                matrix = np.frombuffer(b"".join(r["vector"] for r in rows), dtype="<f4").reshape(-1, dimensions)
                scores = np.einsum("ij,j->i", matrix, q)
            else:
                scores = [sum(a*b for a,b in zip(q,struct.unpack("<"+"f"*dimensions,r["vector"]))) for r in rows]
            for row, score in zip(rows, scores):
                score = float(score)
                if not math.isfinite(score) or score < MIN_SIMILARITY:
                    continue
                mid = row["source_id"]
                prev = best.get(mid)
                if prev is None or score > prev[0]:
                    best[mid] = (score, row["offset"], row["size"])
            if len(best) > limit * 4:
                best = dict(heapq.nlargest(limit * 2, best.items(), key=lambda entry: (entry[1][0], entry[0])))
        return heapq.nlargest(limit, best.items(), key=lambda entry: (entry[1][0], entry[0]))

    def search(self, chat, prompt, before_id, limit=8, *, include_documents=False, exclude_document_ids=(), document_id=None):
        """Return semantic snippets and fact ranking, never block chat on failure."""
        empty = ([],{},[]) if include_documents else ([],{})
        scopes = self._scopes(chat)
        if not scopes or not prompt.strip() or self.cooldown > time.monotonic():
            return empty
        try:
            model = self.settings()["model"]
            if not model or ram_pressure():
                return empty
            key = self._prepare_key(model)
            if not key:
                return empty
            with self.store.connect() as db:
                if not db.execute("SELECT 1 FROM semantic_chunks UNION ALL SELECT 1 FROM document_vectors LIMIT 1").fetchone():
                    return empty
            result = self.provider.embed(model, [embedding_input(model, prompt[:2000], "query")])
            if self._identity(model) != key:
                return empty
            if len(result) != 1:
                return empty
            query = pack_vector(result[0])
            dim = len(query)//4
            where = "m.chat_id<>? AND m.recall_scope IN (" + ",".join("?" for _ in scopes) + ") AND m.chat_id IN (SELECT id FROM chats WHERE project_id IS ?)"
            params = [chat["id"], *scopes, chat.get("project_id")]
            if before_id is not None:
                where = "(" + where + ") OR (m.chat_id=? AND m.id<? AND m.recall_scope>=0)"
                params += [chat["id"], before_id]
            with self.store.connect() as db:
                if db.execute("SELECT model_key FROM semantic_settings WHERE id=1").fetchone()[0] != key:
                    return empty
                ranked = self._top(db.execute("""SELECT c.source_id,c.offset,c.size,c.vector
                    FROM semantic_chunks c JOIN messages m ON m.id=c.source_id
                    WHERE c.kind='message' AND c.dimensions=? AND (""" + where + ")", [dim, *params]), query, limit)
                direct = []
                ranked_ids = {mid for mid, _ in ranked}
                for mid, (score, offset, size) in ranked:
                    row = db.execute("""SELECT id,chat_id,role,substr(content,?,?) AS content,
                        created,persona_name FROM messages WHERE id=?""", (offset+1, size, mid)).fetchone()
                    if not row:
                        continue
                    direct.append({**dict(row), "semantic_score": score})
                # Neighbors supply context, not independent similarity evidence.
                # Reserve at most two places; prioritize actual ranked matches.
                primary_count = max(1, limit - min(2, limit // 3))
                primary = direct[:primary_count]
                neighbors, seen = [], set(ranked_ids)
                for row in primary:
                    if len(neighbors) >= min(2, limit - len(primary)):
                        break
                    op, order, role = (">", "ASC", "assistant") if row["role"] == "user" else ("<", "DESC", "user")
                    neighbor = db.execute("SELECT id,chat_id,role,substr(content,1,?) AS content,created,persona_name"
                        " FROM messages WHERE chat_id=? AND id" + op + "? ORDER BY id " + order + " LIMIT 1",
                        (CHUNK_SIZE, row["chat_id"], row["id"])).fetchone()
                    if (neighbor and neighbor["role"] == role and neighbor["id"] not in seen
                            and db.execute("SELECT 1 FROM messages m WHERE m.id=? AND (" + where + ")",
                                           [neighbor["id"], *params]).fetchone()):
                        neighbors.append(dict(neighbor))
                        seen.add(neighbor["id"])
                records = primary + neighbors + direct[primary_count:limit-len(neighbors)]
                conditions, fact_params = [], []
                if 0 in scopes:
                    conditions.append("m.persona_id IS NULL")
                personal = [scope for scope in scopes if scope != 0]
                if personal:
                    conditions.append("m.persona_id IN (" + ",".join("?" for _ in personal) + ")")
                    fact_params.extend(personal)
                project_filter = " AND m.project_id IS NULL"
                if chat.get("project_id") is not None:
                    project_filter = " AND (m.project_id IS NULL OR m.project_id=?)"
                    fact_params.append(chat["project_id"])
                fact_rank = self._top(db.execute("""SELECT c.source_id,c.offset,c.size,c.vector
                    FROM semantic_chunks c JOIN memories m ON m.id=c.source_id
                    WHERE c.kind='fact' AND m.retired_at IS NULL AND c.dimensions=? AND (""" + " OR ".join(conditions) + ")" + project_filter, [dim,*fact_params]), query, 16)
                facts = {mid: score for mid, (score, _, _) in fact_rank}
                documents = []
                if include_documents:
                    access, bindings = document_access(chat,exclude_document_ids)
                    if document_id is not None:
                        access += " AND a.id=?"
                        bindings.append(document_id)
                    # Broad queries rank one best passage per document, so one
                    # repetitive large file cannot crowd out every other file.
                    grouping = "p.id AS source_id" if document_id is not None else "a.id AS source_id"
                    ranked_docs = self._top(db.execute(
                        "SELECT "+grouping+",p.id AS offset,length(p.content) AS size,v.vector FROM "+DOCUMENT_JOIN+
                        " JOIN document_vectors v ON v.passage_id=p.id WHERE v.dimensions=? AND "+access,
                        [dim,*bindings]), query, DOCUMENT_LIMIT*3)
                    for _,(_,passage_id,_) in ranked_docs:
                        row = db.execute("SELECT "+DOCUMENT_FIELDS+" FROM "+DOCUMENT_JOIN+" WHERE p.id=? AND "+access,
                                         [passage_id,*bindings]).fetchone()
                        if row:
                            documents.append(dict(row))
                    documents = diversify(documents)

            self.error = ""
            return (records,facts,documents) if include_documents else (records,facts)
        except Exception:
            self.error = "Семантическая модель недоступна; работает текстовый поиск."
            self.cooldown = time.monotonic() + 20
            return empty
