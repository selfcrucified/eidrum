"""Incremental, extractive hierarchy over the original chat archive.

Every excerpt points to a real message. Scope and project filtering happen in
SQLite before any excerpt is sent to the model. The hierarchy is an aid to
navigation, never a replacement for the source archive.
"""
import json
import re
import threading
from datetime import datetime

from .recall import keywords, relevance, excerpt

BLOCK_SIZE = 16
FANOUT = 4
NODE_ENTRIES = 8
ENTRY_CHARS = 220
SUMMARY_CHARS = 1400
MAX_LEVEL = 16

SIGNALS = (
    ("Проблема", re.compile(r"\b(?:ошиб\w*|сломал\w*|не работает|не получ\w*|сбой\w*|блокер\w*|failed|error|bug)\b", re.I)),
    ("Следующий шаг", re.compile(r"\b(?:остал\w*|следующ\w*|далее|планиру\w*|надо|нужно|потом|next|todo)\b", re.I)),
    ("Решение", re.compile(r"\b(?:решил\w*|решение|выбра\w*|утверд\w*|фиксиру\w*|запомни|решаем|chosen|decided)\b", re.I)),
    ("Результат", re.compile(r"\b(?:готово|сделал\w*|исправил\w*|проверил\w*|работает|заверш\w*|прош[её]л\w*|done|fixed)\b", re.I)),
)
ACK = re.compile(r"^(?:д|дв|да|нет|ок(?:ей)?|ага|угу|понятно|спасибо|продолжай|дальше|yes|no|ok)[.!\s]*$", re.I)


def migrate_summary_schema(db):
    columns = {row["name"] for row in db.execute("PRAGMA table_info(messages)")}
    if "summary_sources" not in columns:
        db.execute("ALTER TABLE messages ADD COLUMN summary_sources TEXT NOT NULL DEFAULT '[]'")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS summary_settings (
            id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS summary_state (
            chat_id TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE,
            last_id INTEGER NOT NULL DEFAULT 0, pending INTEGER NOT NULL DEFAULT 0,
            covered INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS summary_queue ON summary_state(pending,chat_id);
        CREATE TABLE IF NOT EXISTS summary_nodes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            scope INTEGER, level INTEGER NOT NULL,
            first_id INTEGER NOT NULL,last_id INTEGER NOT NULL,
            first_created REAL NOT NULL,last_created REAL NOT NULL,
            message_count INTEGER NOT NULL, entries TEXT NOT NULL,
            search_text TEXT NOT NULL, parent_id INTEGER REFERENCES summary_nodes(id)
                ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS summary_chat_level ON summary_nodes(chat_id,scope,level,parent_id,last_id);
        CREATE INDEX IF NOT EXISTS summary_chat_range ON summary_nodes(chat_id,first_id,last_id);
        CREATE INDEX IF NOT EXISTS summary_parent ON summary_nodes(parent_id);
    """)
    # Seed only on migration; thereafter triggers keep the durable queue current.
    if not db.execute("SELECT 1 FROM summary_settings WHERE id=1").fetchone():
        db.execute("""INSERT OR IGNORE INTO summary_state(chat_id,pending)
            SELECT m.chat_id,count(*) FROM messages m JOIN chats c ON c.id=m.chat_id GROUP BY m.chat_id""")
        db.execute("INSERT INTO summary_settings(id,enabled) VALUES(1,1)")
    db.executescript("""
        CREATE TRIGGER IF NOT EXISTS summary_message_insert AFTER INSERT ON messages BEGIN
            INSERT INTO summary_state(chat_id,pending) VALUES(new.chat_id,1)
            ON CONFLICT(chat_id) DO UPDATE SET pending=CASE WHEN pending<0 THEN pending ELSE pending+1 END;
        END;
        CREATE TRIGGER IF NOT EXISTS summary_message_update
            AFTER UPDATE OF content,role,created,recall_scope,persona_name,chat_id ON messages
            WHEN old.content IS NOT new.content OR old.role IS NOT new.role
              OR old.created IS NOT new.created OR old.recall_scope IS NOT new.recall_scope
              OR old.persona_name IS NOT new.persona_name OR old.chat_id IS NOT new.chat_id BEGIN
            DELETE FROM summary_nodes WHERE chat_id IN (old.chat_id,new.chat_id);
            UPDATE summary_state SET last_id=0,pending=-1,covered=0 WHERE chat_id IN (old.chat_id,new.chat_id);
        END;
        CREATE TRIGGER IF NOT EXISTS summary_message_delete AFTER DELETE ON messages BEGIN
            DELETE FROM summary_nodes WHERE chat_id=old.chat_id;
            UPDATE summary_state SET last_id=0,pending=-1,covered=0 WHERE chat_id=old.chat_id;
        END;
        CREATE TRIGGER IF NOT EXISTS summary_chat_delete AFTER DELETE ON chats BEGIN
            DELETE FROM summary_nodes WHERE chat_id=old.id;
            DELETE FROM summary_state WHERE chat_id=old.id;
        END;
    """)


def _entry(row):
    # A huge single message does not exhaust RAM. SQL supplies head and tail.
    text = (row["head"] or "") + ("\n"+row["tail"] if row["tail"] else "")
    if not text.strip():
        return None
    pieces = [" ".join(s.split()) for s in re.split(r"\n+|(?<=[.!?;])\s+", text) if s.strip()]
    candidates = []
    for pos, part in enumerate(pieces):
        signal = next((name for name,pattern in SIGNALS if pattern.search(part)), "")
        # A long sentence may hold a checkpoint far from the beginning.
        terms = []
        if signal:
            match = next(pattern.search(part) for name,pattern in SIGNALS if name==signal)
            terms = [match.group(0)]
        score = (4 if signal else 0)+min(3,len(keywords(part))*.3)+(.3 if pos==len(pieces)-1 else 0)
        if ACK.fullmatch(part):
            score -= 6
        candidates.append((score,pos,excerpt(part,terms,ENTRY_CHARS),signal))
    if not candidates:
        return None
    score,_,quote,signal = max(candidates,key=lambda item:(item[0],item[1]))
    return {"message_id":row["id"],"created":row["created"],"role":row["role"],
            "speaker":(row["persona_name"] or "")[:40] if row["role"]=="assistant" else "",
            "text":quote,"hint":signal,"weight":round(score+(1.5 if row["role"]=="user" else 0),2)}


def _choose(entries, limit=NODE_ENTRIES):
    """Retain chronology and important checkpoints rather than just recent lines."""
    usable = [e for e in entries if e and not ACK.fullmatch(e["text"])]
    if not usable:
        usable = [e for e in entries if e][-2:]
    by_id = {e["message_id"]:e for e in usable}
    rows = sorted(by_id.values(),key=lambda e:e["message_id"])
    if len(rows)<=limit:
        return rows
    # Reserve representative evidence from the beginning and end, then choose
    # high-value lines across four time slices before filling by overall rank.
    chosen = {rows[0]["message_id"]:rows[0],rows[-1]["message_id"]:rows[-1]}
    for i in range(4):
        segment = rows[i*len(rows)//4:(i+1)*len(rows)//4]
        if segment:
            best=max(segment,key=lambda e:(e["weight"],e["message_id"]))
            chosen[best["message_id"]]=best
    for item in sorted(rows,key=lambda e:(-e["weight"],-e["message_id"])):
        if len(chosen)>=limit:
            break
        chosen[item["message_id"]]=item
    return sorted(chosen.values(),key=lambda e:e["message_id"])[:limit]


def _save_node(db,chat_id,scope,level,first_id,last_id,first_created,last_created,count,entries):
    return db.execute("""INSERT INTO summary_nodes(chat_id,scope,level,first_id,last_id,first_created,last_created,
            message_count,entries,search_text) VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (chat_id,scope,level,first_id,last_id,first_created,last_created,count,
         json.dumps(entries,ensure_ascii=False),"\n".join(e["text"] for e in entries))).lastrowid


def _rollup(db,chat_id,scope):
    for level in range(MAX_LEVEL):
        children=db.execute("""SELECT * FROM summary_nodes WHERE chat_id=? AND scope IS ? AND level=?
                              AND parent_id IS NULL ORDER BY last_id,id LIMIT ?""",(chat_id,scope,level,FANOUT)).fetchall()
        if len(children)<FANOUT:
            break
        # The number of root children at each level is bounded by the fanout.
        # All children have the same scope, even when other scopes interleave.
        entries=_choose([entry for child in children for entry in json.loads(child["entries"])])
        parent=_save_node(db,chat_id,scope,level+1,children[0]["first_id"],children[-1]["last_id"],
                          children[0]["first_created"],children[-1]["last_created"],
                          sum(c["message_count"] for c in children),entries)
        db.executemany("UPDATE summary_nodes SET parent_id=? WHERE id=?",[(parent,c["id"]) for c in children])


def advance_summary(store, chat_id=None):
    """Process at most one block transactionally, including any resulting rollups."""
    with store.connect() as db:
        filt=" AND chat_id=?" if chat_id is not None else ""
        if not db.execute("SELECT enabled FROM summary_settings WHERE id=1").fetchone()[0]:
            return False
        if not db.execute("SELECT 1 FROM summary_state WHERE (pending>=? OR pending<0)"+filt+" LIMIT 1",
                          [BLOCK_SIZE,*([chat_id] if chat_id is not None else [])]).fetchone():
            return False
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT enabled FROM summary_settings WHERE id=1").fetchone()[0]:
            return False
        state=db.execute("SELECT * FROM summary_state WHERE (pending>=? OR pending<0)"+filt+
                         " ORDER BY pending,chat_id LIMIT 1", [BLOCK_SIZE,*([chat_id] if chat_id is not None else [])]).fetchone()
        if state is None:
            return False
        cid=state["chat_id"]
        pending=state["pending"]
        if pending<0:
            pending=db.execute("SELECT count(*) FROM messages WHERE chat_id=? AND id>?",(cid,state["last_id"])).fetchone()[0]
            db.execute("UPDATE summary_state SET pending=? WHERE chat_id=?",(pending,cid))
        if pending<BLOCK_SIZE:
            return True
        rows=db.execute("""SELECT id,role,created,recall_scope,persona_name,substr(content,1,3000) AS head,
            CASE WHEN length(content)>4500 THEN substr(content,-1500) WHEN length(content)>3000
                 THEN substr(content,3001) ELSE '' END AS tail
            FROM messages WHERE chat_id=? AND id>? ORDER BY id LIMIT ?""",(cid,state["last_id"],BLOCK_SIZE)).fetchall()
        if len(rows)<BLOCK_SIZE:
            # Defensive repair for an inconsistent imported queue.
            db.execute("UPDATE summary_state SET pending=? WHERE chat_id=?",(len(rows),cid))
            return True
        groups={}
        for row in rows:
            groups.setdefault(row["recall_scope"],[]).append(row)
        for scope,messages in groups.items():
            first,last=messages[0],messages[-1]
            entries=_choose([_entry(row) for row in messages])
            _save_node(db,cid,scope,0,first["id"],last["id"],first["created"],last["created"],len(messages),entries)
            _rollup(db,cid,scope)
        db.execute("UPDATE summary_state SET last_id=?,pending=?,covered=covered+? WHERE chat_id=?",
                   (rows[-1]["id"],pending-len(rows),len(rows),cid))
        return True


def summary_status(store):
    with store.connect() as db:
        row=db.execute("""SELECT (SELECT enabled FROM summary_settings WHERE id=1) AS enabled,
             (SELECT count(*) FROM summary_nodes WHERE level=0) AS blocks,
             (SELECT count(*) FROM summary_nodes WHERE level>0) AS rollups,
             (SELECT coalesce(sum(covered),0) FROM summary_state) AS covered,
             (SELECT coalesce(sum(CASE WHEN pending>=? THEN pending ELSE 0 END),0) FROM summary_state) AS waiting,
             (SELECT count(*) FROM summary_state WHERE pending<0) AS dirty_chats,
             (SELECT coalesce(max(level),0) FROM summary_nodes) AS max_level""",(BLOCK_SIZE,)).fetchone()
        return dict(row)


def configure_summaries(store, *, enabled=None, rebuild=False):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if enabled is not None:
            if type(enabled) is not bool:
                raise ValueError("Некорректный режим конспектов")
            db.execute("UPDATE summary_settings SET enabled=? WHERE id=1",(int(enabled),))
        if rebuild:
            db.execute("DELETE FROM summary_nodes")
            db.execute("UPDATE summary_state SET last_id=0,pending=-1,covered=0")
    return summary_status(store)


def _access(chat,before_id):
    mode,profile=chat.get("memory_mode","shared"),chat.get("persona_profile_id")
    scopes=[0] if mode=="shared" else [profile] if mode=="personal" and profile is not None else [0,profile] if mode=="mixed" and profile is not None else []
    clauses,params=[],[]
    if before_id is not None:
        clauses.append("(s.chat_id=? AND s.last_id<?)")
        params += [chat["id"],before_id]
    if scopes:
        clauses.append("(s.chat_id<>? AND c.project_id IS ? AND s.scope IN ("+",".join("?" for _ in scopes)+"))")
        params += [chat["id"],chat.get("project_id"),*scopes]
    return ("("+" OR ".join(clauses)+")",params) if clauses else ("0",[])


def _node(row):
    item=dict(row)
    item["entries"]=json.loads(item["entries"])
    item.pop("search_text",None)
    return item


def recall_summaries(store,chat,before_id,records,*,resume=False):
    """Context from exact episodic hits plus the older same-chat summary forest."""
    where,params=_access(chat,before_id)
    nodes=[]
    with store.connect() as db:
        db.execute("BEGIN")
        if not db.execute("SELECT enabled FROM summary_settings WHERE id=1").fetchone()[0]:
            return []
        base="SELECT s.* FROM summary_nodes s JOIN chats c ON c.id=s.chat_id WHERE "+where
        # Follow actual raw retrieval hits to their leaf; this includes semantic
        # hits even when the abstracted text doesn't share their keywords.
        for record in records[:8]:
            row=db.execute(base+""" AND s.level=0 AND s.chat_id=? AND s.first_id<=? AND s.last_id>=?
                AND s.scope IS (SELECT recall_scope FROM messages WHERE id=? AND chat_id=?) LIMIT 1""",
                [*params,record["chat_id"],record["id"],record["id"],record["id"],record["chat_id"]]).fetchone()
            if row:
                nodes.append(_node(row))
        anchors=nodes
        nodes=[]
        # The fully older forest roots cover long-range context; a root partly
        # inside the recent window is represented by its eligible descendants.
        if before_id is not None:
            common=base+""" AND s.chat_id=? AND (s.parent_id IS NULL OR
                        NOT EXISTS(SELECT 1 FROM summary_nodes parent WHERE parent.id=s.parent_id AND parent.last_id<?))"""
            roots=db.execute(common+" ORDER BY s.last_id DESC,s.level DESC LIMIT 2",[*params,chat["id"],before_id]).fetchall()
            largest=db.execute(common+" ORDER BY s.message_count DESC,s.last_id DESC LIMIT 1",[*params,chat["id"],before_id]).fetchone()
            # Prioritize the recent checkpoint and the broad earlier history.
            nodes.extend(_node(row) for row in roots[:1])
            if largest:
                nodes.append(_node(largest))
            nodes.extend(_node(row) for row in roots[1:])
        elif resume and records:
            # Resume the chat that raw retrieval selected, not an unrelated old
            # chat merely because it has a summary. For each allowed scope roots
            # remain disjoint, and the most recent checkpoint is preferred.
            cid=records[0]["chat_id"]
            roots=db.execute(base+" AND s.chat_id=? AND s.parent_id IS NULL ORDER BY s.last_id DESC LIMIT 2",
                             [*params,cid]).fetchall()
            nodes.extend(_node(row) for row in roots)
        # One broad ancestor of the strongest hit can provide the progression
        # of the surrounding historical discussion even outside resume mode.
        if anchors:
            ancestor=db.execute("""WITH RECURSIVE chain(id,parent_id) AS (
                    SELECT id,parent_id FROM summary_nodes WHERE id=?
                    UNION ALL SELECT parent.id,parent.parent_id FROM summary_nodes parent JOIN chain ON parent.id=chain.parent_id
                ) SELECT s.* FROM summary_nodes s JOIN chats c ON c.id=s.chat_id
                JOIN chain ON chain.id=s.id WHERE """+where+" AND s.level>0 ORDER BY s.level DESC LIMIT 1",
                [anchors[0]["id"],*params]).fetchone()
            if ancestor:
                nodes.append(_node(ancestor))
        nodes.extend(anchors)
    unique={}
    for node in nodes:
        if node["entries"]:
            unique.setdefault(node["id"],node)
    return list(unique.values())


def summary_lines(nodes,terms,budget=SUMMARY_CHARS,raw_ids=()):
    """Bounded, source-labelled excerpts; avoid repeating already recalled raw turns."""
    candidates=[]
    skip=set(raw_ids)
    # First take a representative line from each node (broad chronological
    # coverage), then the remaining relevant lines. Never fabricate a summary.
    options=[]
    for node in nodes:
        entries=sorted((e for e in node["entries"] if e["message_id"] not in skip),
                       key=lambda e:(-relevance(e["text"],terms),-e["weight"],-e["message_id"]))
        if entries:
            options.append((node,entries))
    for node,entries in options:
        candidates.append((node,entries[0]))
    for node,entries in options:
        candidates.extend((node,e) for e in entries[1:])
    chosen=[]
    for node,e in candidates:
        if e["message_id"] in skip:
            continue
        label=f"- [{datetime.fromtimestamp(e['created']).strftime('%Y-%m-%d')}; {'Пользователь' if e['role']=='user' else e['speaker'] or 'Ассистент'}; запись {e['message_id']}] "
        if budget<len(label)+30:
            continue
        line=label+excerpt(e["text"],terms,min(ENTRY_CHARS,budget-len(label)-1))
        chosen.append((node,e,line))
        skip.add(e["message_id"])
        budget-=len(line)+1
        if budget<60 or len(chosen)>=12:
            break
    chosen.sort(key=lambda pair:pair[1]["message_id"])
    return [line for _,_,line in chosen],[{"chat_id":node["chat_id"],"message_id":e["message_id"]} for node,e,_ in chosen]


def list_summaries(store, *, project_filter=None, filter_project=False, chat_id=None, query="", before=None, roots=True, limit=30):
    """Explicit local-owner catalogue (not a model operation)."""
    where,params=[],[]
    if filter_project:
        where.append("c.project_id IS ?");params.append(project_filter)
    if chat_id:
        where.append("s.chat_id=?");params.append(chat_id)
    if query:
        where.append("instr(unicode_fold(s.search_text),?)>0");params.append(query.casefold()[:200])
    if before is not None:
        where.append("s.id<?");params.append(before)
    if roots and not query:
        where.append("s.parent_id IS NULL")
    with store.connect() as db:
        db.create_function("unicode_fold",1,lambda text:(text or "").casefold())
        rows=db.execute("SELECT s.*,c.project_id FROM summary_nodes s JOIN chats c ON c.id=s.chat_id"+
                        (" WHERE "+" AND ".join(where) if where else "")+" ORDER BY s.id DESC LIMIT ?",[*params,limit+1]).fetchall()
    return {"summaries":[_node(row) for row in rows[:limit]],"next_before":rows[limit-1]["id"] if len(rows)>limit else None}


class SummaryWorker:
    """CPU-only maintenance; a separate lock serializes backup database swaps."""
    def __init__(self,store,maintenance_lock,active,*,autostart=True):
        self.store,self.maintenance_lock,self.active=store,maintenance_lock,active
        self.stop_event=threading.Event()
        self.wake=threading.Event()
        self.error=""
        self.thread=None
        if autostart:
            self.thread=threading.Thread(target=self._run,name="eidrum-summaries",daemon=True)
            self.thread.start()

    def notify(self):
        self.wake.set()

    def close(self):
        self.stop_event.set()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=10)

    def _run(self):
        while not self.stop_event.is_set():
            wait=3
            if self.maintenance_lock.acquire(blocking=False):
                try:
                    if not self.active:
                        progressed=advance_summary(self.store)
                        self.error=""
                        wait=.08 if progressed else 3
                except Exception:
                    self.error="Построение конспектов временно приостановлено; оригиналы сохранены."
                    wait=5
                finally:
                    self.maintenance_lock.release()
            self.wake.wait(wait)
            self.wake.clear()
