"""Local, evidence-grounded knowledge graph built from approved memories."""
import json, re, threading, time

SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge_state(memory_id INTEGER PRIMARY KEY REFERENCES memories(id) ON DELETE CASCADE, version INTEGER NOT NULL, processed REAL NOT NULL);
CREATE TABLE IF NOT EXISTS knowledge_entities(id INTEGER PRIMARY KEY AUTOINCREMENT, persona_id INTEGER, project_id INTEGER, name TEXT NOT NULL, normalized TEXT NOT NULL, kind TEXT NOT NULL, UNIQUE(persona_id,project_id,normalized,kind));
CREATE TABLE IF NOT EXISTS knowledge_relations(id INTEGER PRIMARY KEY AUTOINCREMENT, persona_id INTEGER, project_id INTEGER, subject_id INTEGER NOT NULL REFERENCES knowledge_entities(id) ON DELETE CASCADE, predicate TEXT NOT NULL, object_id INTEGER NOT NULL REFERENCES knowledge_entities(id) ON DELETE CASCADE, memory_id INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE, evidence TEXT NOT NULL, confidence REAL NOT NULL, created REAL NOT NULL, UNIQUE(memory_id,subject_id,predicate,object_id));
CREATE UNIQUE INDEX IF NOT EXISTS knowledge_entity_scope ON knowledge_entities(COALESCE(persona_id,-1),COALESCE(project_id,-1),normalized,kind);
CREATE INDEX IF NOT EXISTS knowledge_relation_scope ON knowledge_relations(persona_id,project_id,subject_id);
CREATE INDEX IF NOT EXISTS knowledge_relation_memory ON knowledge_relations(memory_id);
CREATE TRIGGER IF NOT EXISTS knowledge_memory_update
AFTER UPDATE OF content,persona_id,project_id,version_no ON memories BEGIN
  DELETE FROM knowledge_relations WHERE memory_id=old.id;
  DELETE FROM knowledge_state WHERE memory_id=old.id;
END;
CREATE TRIGGER IF NOT EXISTS knowledge_memory_retire
AFTER UPDATE OF retired_at ON memories WHEN new.retired_at IS NOT NULL BEGIN
  DELETE FROM knowledge_relations WHERE memory_id=old.id;
  DELETE FROM knowledge_state WHERE memory_id=old.id;
END;
"""
PROMPT = """Extract explicit relationships from approved memory facts. Return JSON only: {"relations":[{"subject":"...","subject_type":"person|project|product|organization|concept|place|other","predicate":"short verb phrase","object":"...","object_type":"person|project|product|organization|concept|place|other","evidence":"exact substring from the fact","confidence":0.0}]}. Max 5. Only explicit facts, no guesses, no generic user-interest inference. Evidence must be exact and confidence >=0.8. No sensitive personal facts. If no clear relation return empty array."""

def migrate_knowledge_schema(db): db.executescript(SCHEMA)

def extract(provider, model, content):
    stream=provider.stream(model,[{"role":"system","content":PROMPT},{"role":"user","content":content[:1600]}]); chunks=[]
    try:
        for chunk in stream:
            part=chunk.get("message",{}).get("content","")
            if part: chunks.append(part)
            if chunk.get("done"): break
    finally: stream.close()
    raw="".join(chunks).strip(); raw=re.sub(r"^```(?:json)?\s*|\s*```$","",raw,flags=re.I)
    a,b=raw.find("{"),raw.rfind("}")
    if a<0 or b<=a: raise ValueError("Invalid graph JSON")
    data=json.loads(raw[a:b+1]); rows=data.get("relations") if isinstance(data,dict) else None
    if not isinstance(rows,list): raise ValueError("Missing relations")
    result=[]
    for r in rows[:5]:
        if not isinstance(r,dict): continue
        subject=r.get("subject"); obj=r.get("object"); pred=r.get("predicate"); ev=r.get("evidence"); conf=r.get("confidence")
        if not all(isinstance(x,str) and 1<=len(x.strip())<=100 for x in (subject,obj,pred)) or not isinstance(ev,str) or not ev.strip() or ev.strip().casefold() not in content.casefold(): continue
        if isinstance(conf,bool) or not isinstance(conf,(int,float)) or not .8<=conf<=1: continue
        result.append((subject.strip(),str(r.get("subject_type","other")),pred.strip(),obj.strip(),str(r.get("object_type","other")),ev.strip(),float(conf)))
    return result

class KnowledgeGraph:
    def __init__(self,store,provider,inference_lock,active=None,autostart=True):
        self.store,self.provider,self.lock=store,provider,inference_lock
        self.active=active if active is not None else set()
        self.stop=threading.Event(); self.wake=threading.Event(); self.error=""; self.thread=None
        if autostart: self.thread=threading.Thread(target=self._run,name="eidrum-knowledge",daemon=True); self.thread.start()
    def notify(self): self.wake.set()
    def close(self):
        self.stop.set(); self.wake.set()
        if self.thread: self.thread.join(timeout=10)
    def process_one(self):
        with self.store.connect() as db:
            row=db.execute("SELECT m.* FROM memories m LEFT JOIN knowledge_state s ON s.memory_id=m.id AND s.version=m.version_no WHERE m.retired_at IS NULL AND s.memory_id IS NULL ORDER BY m.updated DESC LIMIT 1").fetchone()
        if not row: return False
        item=dict(row)
        models=self.provider.models()
        if not models: raise RuntimeError("\u041d\u0435\u0442 \u0434\u043e\u0441\u0442\u0443\u043f\u043d\u043e\u0439 \u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e\u0439 \u043c\u043e\u0434\u0435\u043b\u0438 \u0434\u043b\u044f \u043f\u043e\u0441\u0442\u0440\u043e\u0435\u043d\u0438\u044f \u0433\u0440\u0430\u0444\u0430")
        model=models[0]
        if item.get("source_chat"):
            with self.store.connect() as db:
                source=db.execute("SELECT model FROM chats WHERE id=?",(item["source_chat"],)).fetchone()
            if source and source["model"] in models: model=source["model"]
        relations=extract(self.provider,model,item["content"])
        with self.store.connect() as db:
            current=db.execute("SELECT version_no,retired_at FROM memories WHERE id=?",(item["id"],)).fetchone()
            if not current or current["retired_at"] is not None: return True
            if current["version_no"]!=item["version_no"]: return True
            db.execute("DELETE FROM knowledge_relations WHERE memory_id=?",(item["id"],))
            for subject,st,pred,obj,ot,evidence,confidence in relations:
                ids=[]
                for name,kind in ((subject,st),(obj,ot)):
                    norm=" ".join(name.casefold().split())
                    db.execute("INSERT OR IGNORE INTO knowledge_entities(persona_id,project_id,name,normalized,kind) VALUES(?,?,?,?,?)",(item["persona_id"],item["project_id"],name,norm,kind))
                    ids.append(db.execute("SELECT id FROM knowledge_entities WHERE persona_id IS ? AND project_id IS ? AND normalized=? AND kind=?",(item["persona_id"],item["project_id"],norm,kind)).fetchone()[0])
                db.execute("INSERT OR IGNORE INTO knowledge_relations(persona_id,project_id,subject_id,predicate,object_id,memory_id,evidence,confidence,created) VALUES(?,?,?,?,?,?,?,?,?)",(item["persona_id"],item["project_id"],ids[0],pred,ids[1],item["id"],evidence,confidence,time.time()))
            db.execute("INSERT OR REPLACE INTO knowledge_state(memory_id,version,processed) VALUES(?,?,?)",(item["id"],item["version_no"],time.time()))
        return True
    def status(self):
        with self.store.connect() as db:
            relations=db.execute("SELECT count(*) FROM knowledge_relations r JOIN memories m ON m.id=r.memory_id JOIN knowledge_state k ON k.memory_id=m.id AND k.version=m.version_no WHERE m.retired_at IS NULL").fetchone()[0]
            entities=db.execute("SELECT count(*) FROM (SELECT r.subject_id AS id FROM knowledge_relations r JOIN memories m ON m.id=r.memory_id JOIN knowledge_state k ON k.memory_id=m.id AND k.version=m.version_no WHERE m.retired_at IS NULL UNION SELECT r.object_id AS id FROM knowledge_relations r JOIN memories m ON m.id=r.memory_id JOIN knowledge_state k ON k.memory_id=m.id AND k.version=m.version_no WHERE m.retired_at IS NULL)").fetchone()[0]
            pending=db.execute("SELECT count(*) FROM memories m LEFT JOIN knowledge_state s ON s.memory_id=m.id AND s.version=m.version_no WHERE m.retired_at IS NULL AND s.memory_id IS NULL").fetchone()[0]
            return {"entities":entities,"relations":relations,"pending":pending,"error":self.error}
    def search(self,chat,terms,limit=12):
        if not terms: return []
        where,params=self.store._memory_read_scope(chat,"r.")
        if where=="0": return []
        with self.store.connect() as db:
            db.create_function("unicode_fold",1,lambda value:(value or "").casefold())
            match=" OR ".join("instr(unicode_fold(s.name||' '||r.predicate||' '||o.name||' '||r.evidence),?)>0" for _ in terms)
            rows=db.execute("SELECT s.name AS subject,r.predicate,o.name AS object,r.evidence,r.memory_id,r.confidence FROM knowledge_relations r JOIN memories m ON m.id=r.memory_id JOIN knowledge_state k ON k.memory_id=m.id AND k.version=m.version_no JOIN knowledge_entities s ON s.id=r.subject_id JOIN knowledge_entities o ON o.id=r.object_id WHERE m.retired_at IS NULL AND ("+where+") AND ("+match+") ORDER BY r.confidence DESC,r.created DESC LIMIT ?",(*params,*[t.casefold() for t in terms],limit)).fetchall()
        return [dict(x) for x in rows]
    def _run(self):
        while not self.stop.is_set():
            wait=4
            if not self.active and self.lock.acquire(blocking=False):
                try:
                    if not self.stop.is_set() and not self.active: self.error=""; wait=1 if self.process_one() else 5
                except Exception as exc: self.error=str(exc)[:240]; wait=20
                finally: self.lock.release()
            self.wake.wait(wait); self.wake.clear()