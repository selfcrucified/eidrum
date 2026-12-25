"""Evidence-grounded, model-assisted memory curation."""
import json
from .background import BackgroundDeferred, IdlePolicy
import re
import time

MAX_MESSAGES = 48
MAX_INPUT_CHARS = 18000
MIN_CONFIDENCE = 0.72
CATEGORIES = {
    "profile": "\u041f\u0440\u043e\u0444\u0438\u043b\u044c",
    "preference": "\u041f\u0440\u0435\u0434\u043f\u043e\u0447\u0442\u0435\u043d\u0438\u0435",
    "project": "\u041f\u0440\u043e\u0435\u043a\u0442",
    "decision": "\u0420\u0435\u0448\u0435\u043d\u0438\u0435",
    "constraint": "\u041e\u0433\u0440\u0430\u043d\u0438\u0447\u0435\u043d\u0438\u0435",
    "workflow": "\u0420\u0430\u0431\u043e\u0447\u0438\u0439 \u043f\u0440\u043e\u0446\u0435\u0441\u0441",
}
DIRECT_SIGNAL = re.compile(
    r"(?i)(?:\b(?:i prefer|i like|i love|i dislike|i hate|i work|i use|i chose|i choose|i decided|i plan|important to me|we chose|we decided|we will use|the project is|project name is|official name is|always|never|going forward|by default)\b"
    r"|(?<![\u0430-\u044f\u0451])(?:"
    r"\u044f \u043f\u0440\u0435\u0434\u043f\u043e\u0447\u0438\u0442\u0430\u044e|\u044f \u043b\u044e\u0431\u043b\u044e|\u044f \u043d\u0435 \u043b\u044e\u0431\u043b\u044e|"
    r"\u043c\u043d\u0435 \u043d\u0440\u0430\u0432\u0438\u0442\u0441\u044f|\u043c\u043d\u0435 \u043d\u0435 \u043d\u0440\u0430\u0432\u0438\u0442\u0441\u044f|\u043c\u043d\u0435 \u0432\u0430\u0436\u043d\u043e|"
    r"\u044f \u0440\u0430\u0431\u043e\u0442\u0430\u044e|\u044f \u0438\u0441\u043f\u043e\u043b\u044c\u0437\u0443\u044e|\u044f \u0432\u044b\u0431\u0440\u0430\u043b|\u043c\u044b \u0432\u044b\u0431\u0440\u0430\u043b\u0438|"
    r"\u044f \u0440\u0435\u0448\u0438\u043b|\u043c\u044b \u0440\u0435\u0448\u0438\u043b\u0438|\u044f \u043f\u043b\u0430\u043d\u0438\u0440\u0443\u044e|"
    r"\u043f\u0440\u043e\u0435\u043a\u0442 \u043f\u0435\u0440\u0435\u0438\u043c\u0435\u043d\u043e\u0432\u044b\u0432\u0430\u0435\u043c|\u043f\u0440\u043e\u0435\u043a\u0442 \u043d\u0430\u0437\u044b\u0432\u0430\u0435\u0442\u0441\u044f|"
    r"\u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0435 \u043f\u0440\u043e\u0435\u043a\u0442\u0430 \u0431\u0443\u0434\u0435\u0442|\u043e\u0444\u0438\u0446\u0438\u0430\u043b\u044c\u043d\u043e\u0435 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0435 \u0431\u0443\u0434\u0435\u0442|"
    r"\u043f\u043e \u0443\u043c\u043e\u043b\u0447\u0430\u043d\u0438\u044e|\u0432\u0441\u0435\u0433\u0434\u0430|\u043d\u0438\u043a\u043e\u0433\u0434\u0430|\u043d\u0435 \u0438\u0441\u043f\u043e\u043b\u044c\u0437\u0443\u0439|\u0438\u0441\u043f\u043e\u043b\u044c\u0437\u0443\u0439 \u0432\u0441\u0435\u0433\u0434\u0430"
    r")(?![\u0430-\u044f\u0451]))"
)
DURABLE_SIGNAL = DIRECT_SIGNAL
TRANSIENT_SIGNAL = re.compile(
    r"(?i)(?:\b(?:right now|today|currently|for now|this joke|that joke|this answer|that answer|this response|this example|this phrase)\b"
    r"|(?<![\u0430-\u044f\u0451])(?:\u0441\u0435\u0439\u0447\u0430\u0441|\u0441\u0435\u0433\u043e\u0434\u043d\u044f|\u043f\u043e\u043a\u0430|\u044d\u0442\u0430 \u0448\u0443\u0442\u043a\u0430|\u044d\u0442\u043e\u0442 \u0430\u043d\u0435\u043a\u0434\u043e\u0442|\u044d\u0442\u043e\u0442 \u043e\u0442\u0432\u0435\u0442|\u044d\u0442\u0430 \u0444\u0440\u0430\u0437\u0430)(?![\u0430-\u044f\u0451]))"
)

SENSITIVE = re.compile(
    r"(?i)(password|passwd|secret|api[ _-]?key|access token|refresh token|private key|\b\d{3}-\d{2}-\d{4}\b|"
    + "\u043f\u0430\u0440\u043e\u043b|\u0441\u0435\u043a\u0440\u0435\u0442|"
    + "\u0442\u043e\u043a\u0435\u043d|\u043a\u043b\u044e\u0447 \u0434\u043e\u0441\u0442\u0443\u043f\u0430|"
    + "\u0434\u0438\u0430\u0433\u043d\u043e\u0437|\u043b\u0435\u0447\u0435\u043d\u0438\u0435|"
    + "\u043c\u0435\u0434\u0438\u0446\u0438\u043d\u0441\u043a|\u0431\u043e\u043b\u0435\u0437\u043d|"
    + "\u0431\u0435\u0440\u0435\u043c\u0435\u043d\u043d\u043e\u0441\u0442|\u0441\u0435\u043a\u0441\u0443\u0430\u043b\u044c\u043d|"
    + "\u0440\u0435\u043b\u0438\u0433\u0438|\u043f\u043e\u043b\u0438\u0442\u0438\u0447\u0435\u0441\u043a|"
    + "\u043a\u0440\u0435\u0434\u0438\u0442\u043d|\u0431\u0430\u043d\u043a\u043e\u0432\u0441\u043a)"
)
SYSTEM_PROMPT = """You are EIDRUM's long-term memory curator. Extract only durable information that will materially improve future conversations.
Return only a JSON object with a top-level memories array. Each item must have: content, category, key, source_message_id, evidence_quote, confidence.
Allowed category values: profile, preference, project, decision, constraint, workflow.
Rules:
- Source IDs refer to the numbered messages below. Evidence must be copied from a USER message, not an assistant message.
- The content may be concise normalization, but it must be fully supported by the evidence quote. If context is needed to interpret a short answer, skip it.
- Extract ONLY durable personal facts, preferences, goals, standing constraints, project decisions and recurring workflows explicitly stated by the user. Require a clear durable signal in the quoted user message (first-person self-description, preference/goal/decision language, project naming, or a standing rule). A one-off reaction, request, joke feedback or opinion about a single answer is NOT a durable preference.
- Extract assertions, not topics. A question about a subject is NOT evidence that the user likes it, chose it, or wants it. Skip questions and requests for information unless the user explicitly states a durable goal or constraint.
- Never write meta-summaries such as "User is asking about...", "User is interested in..." or "User wants to know...". Store the underlying user-stated fact or skip it.
- Skip greetings, one-off questions, temporary states, speculation, assistant-generated claims, inferred identity, and anything uncertain.
- Never extract passwords, credentials, API keys, health/medical details, sexual details, religion, political views, financial account data or other sensitive personal data.
- Do not turn a single purchase or passing curiosity into a lasting preference. Do not duplicate facts already stated in the transcript.
- Russian examples: "\u042f \u043f\u0440\u0435\u0434\u043f\u043e\u0447\u0438\u0442\u0430\u044e \u043a\u0440\u0430\u0442\u043a\u0438\u0435 \u043e\u0442\u0432\u0435\u0442\u044b" is a durable preference; "\u041f\u0440\u043e\u0435\u043a\u0442 \u043f\u0435\u0440\u0435\u0438\u043c\u0435\u043d\u043e\u0432\u044b\u0432\u0430\u0435\u043c \u0432 EIDRUM" is a project decision. "\u041e\u0431\u044a\u044f\u0441\u043d\u0438 \u0435\u0433\u043e \u0441\u043c\u044b\u0441\u043b", "\u0415\u0449\u0451 \u0430\u043d\u0435\u043a\u0434\u043e\u0442" and "\u042d\u0442\u043e \u043d\u0435 \u0441\u043c\u0435\u0448\u043d\u043e" are one-off requests/reactions and must be skipped.
- Do not be overly conservative: when the user explicitly states a preference, goal, stable personal fact or project decision in a declarative sentence, extract it even if it appears only once.
- Use a short stable key only when the fact is naturally single-valued and likely to change over time. Otherwise leave key empty.
- Return at most 8 high-value candidates. Confidence must reflect evidence quality; omit anything below 0.72.
- Preserve the language of the user. No markdown and no commentary."""


def transcript(messages):
    usable = [m for m in messages if m.get("role") in {"user", "assistant"}
              and isinstance(m.get("content"), str) and m["content"].strip()]
    usable = usable[-MAX_MESSAGES:]
    rows, sources, remaining = [], {}, MAX_INPUT_CHARS
    for item in usable:
        mid = item.get("id")
        if type(mid) is not int:
            continue
        content = " ".join(item["content"].split())
        if len(content) > 1600:
            content = content[:1100] + " [...] " + content[-400:]
        content = content[:max(0, remaining - 80)]
        if not content:
            continue
        role = item["role"]
        rows.append(f"[{mid}] {role.upper()}: {content}")
        if role == "user":
            sources[mid] = item["content"]
        remaining -= len(rows[-1]) + 1
        if remaining < 120:
            break
    return "\n".join(rows), sources


def _json_payload(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Curator returned no JSON object")
    value = json.loads(text[start:end + 1])
    if not isinstance(value, dict) or not isinstance(value.get("memories"), list):
        raise ValueError("Curator JSON has no memories array")
    return value["memories"]


def _normalized(text):
    return " ".join(text.casefold().split())


def validate_candidates(raw, sources):
    accepted, seen = [], set()
    for item in raw[:24]:
        if not isinstance(item, dict):
            continue
        mid, quote = item.get("source_message_id"), item.get("evidence_quote")
        content, category, key = item.get("content"), item.get("category"), item.get("key", "")
        confidence = item.get("confidence", 0)
        if isinstance(mid, str) and re.fullmatch(r"[0-9]{1,20}", mid):
            mid = int(mid)
        if type(mid) is not int or mid not in sources:
            continue
        if not isinstance(quote, str) or not 12 <= len(quote.strip()) <= 500:
            continue
        if _normalized(quote) not in _normalized(sources[mid]):
            continue
        if not DURABLE_SIGNAL.search(quote) or TRANSIENT_SIGNAL.search(quote):
            continue
        if not isinstance(content, str) or not 8 <= len(content.strip()) <= 500:
            continue
        if category not in CATEGORIES or not isinstance(key, str) or len(key) > 80:
            continue
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
            continue
        confidence = float(confidence)
        if not MIN_CONFIDENCE <= confidence <= 1:
            continue
        if SENSITIVE.search(content) or SENSITIVE.search(quote):
            continue
        if re.search(r"(?i)^(?:the )?user (?:is asking|asks|wants to know|is interested in|is curious about)\b", content.strip()):
            continue
        if re.search(r"(?i)^\u041f\u043e\u043b\u044c\u0437\u043e\u0432\u0430\u0442\u0435\u043b\u044c (?:\u0441\u043f\u0440\u0430\u0448\u0438\u0432\u0430\u0435\u0442|\u0438\u043d\u0442\u0435\u0440\u0435\u0441\u0443\u0435\u0442\u0441\u044f)", content.strip()):
            continue
        dedupe = (_normalized(content), key.casefold())
        if dedupe in seen:
            continue
        seen.add(dedupe)
        accepted.append({"content": " ".join(content.split()),
                         "category": CATEGORIES[category], "fact_key": key.strip(),
                         "source_message_id": mid, "evidence_quote": " ".join(quote.split()),
                         "confidence": round(confidence, 3), "origin": "model"})
        if len(accepted) >= 8:
            break
    return accepted


def _deterministic_candidates(sources):
    raw=[]
    for mid,source in sources.items():
        for sentence in re.split(r"(?<=[.!?])\s+|\n+",source):
            quote=sentence.strip()
            if not quote or not DIRECT_SIGNAL.search(quote):
                continue
            folded=quote.casefold()
            if re.search(r"(?i)(i prefer|i like|i love|i dislike|i hate|\u043f\u0440\u0435\u0434\u043f\u043e\u0447\u0438\u0442\u0430\u044e|\u043b\u044e\u0431\u043b\u044e|\u043d\u0440\u0430\u0432\u0438\u0442\u0441\u044f)",folded): category="preference"
            elif re.search(r"(?i)(project|\u043f\u0440\u043e\u0435\u043a\u0442|\u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0435|\u043f\u0435\u0440\u0435\u0438\u043c\u0435\u043d|official name)",folded): category="project"
            elif re.search(r"(?i)(decided|chosen|\u0440\u0435\u0448\u0438\u043b|\u0432\u044b\u0431\u0440\u0430\u043b|\u0443\u0442\u0432\u0435\u0440\u0434)",folded): category="decision"
            elif re.search(r"(?i)(always|never|by default|\u043f\u043e \u0443\u043c\u043e\u043b\u0447\u0430\u043d\u0438\u044e|\u0432\u0441\u0435\u0433\u0434\u0430|\u043d\u0438\u043a\u043e\u0433\u0434\u0430|\u043d\u0435 \u0438\u0441\u043f\u043e\u043b\u044c\u0437\u0443\u0439)",folded): category="constraint"
            else: category="profile"
            raw.append({"content":quote,"category":category,"key":"","source_message_id":mid,"evidence_quote":quote,"confidence":0.9})
    return validate_candidates(raw,sources)


def curate(provider, model, messages, *, stream_factory=None):
    """Run one bounded local extraction pass and validate every citation."""
    source_text, sources = transcript(messages)
    if not source_text or not sources:
        return []
    prompt = "Analyze this conversation excerpt. Message IDs and roles are part of the evidence.\n\n" + source_text
    model_candidates=[]
    if provider is not None and model:
        stream=None
        try:
            stream=(stream_factory or provider.stream)(model,[
                {"role":"system","content":SYSTEM_PROMPT},
                {"role":"user","content":prompt},
            ])
            chunks=[]
            for chunk in stream:
                message=chunk.get("message",{})
                if message.get("content"): chunks.append(message["content"])
                if chunk.get("done"): break
            model_candidates=validate_candidates(_json_payload("".join(chunks)),sources)
        except BackgroundDeferred:
            raise
        except Exception:
            # Local inference failures must not block exact, user-authored facts.
            model_candidates=[]
        finally:
            if stream is not None:
                close=getattr(stream,"close",None)
                if close:
                    try: close()
                    except Exception: pass
    seen_quotes=[_normalized(item["evidence_quote"]) for item in model_candidates]
    fallback=[item for item in _deterministic_candidates(sources)
              if not any(q in _normalized(item["evidence_quote"]) or _normalized(item["evidence_quote"]) in q
                         for q in seen_quotes)]
    return (model_candidates+fallback)[:8]


# Durable cursor: curation is incremental and never rescans an unchanged chat.
def migrate_curator_schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS curator_state(
      chat_id TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE,
      last_message_id INTEGER NOT NULL DEFAULT 0, processed REAL NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS curator_state_processed ON curator_state(processed);
    """)


class MemoryCurator:
    """Background candidate extraction. Suggestions require explicit user approval."""
    def __init__(self,store,provider,inference_lock,active,*,autostart=True,policy=None):
        import threading
        self.store,self.provider,self.lock,self.active=store,provider,inference_lock,active
        self.policy=policy or IdlePolicy(active)
        self.stop_event=threading.Event(); self.wake_event=threading.Event()
        self.error=""; self.processed=0; self.suggested=0; self.worker=None
        if autostart:
            self.worker=threading.Thread(target=self._run,name="eidrum-memory-curator",daemon=True); self.worker.start()

    def notify(self): self.wake_event.set()

    def close(self):
        self.stop_event.set(); self.wake_event.set()
        if self.worker: self.worker.join(timeout=10)

    def _pending_chat(self):
        with self.store.connect() as db:
            return db.execute("""SELECT c.id,c.model,c.created,coalesce(s.last_message_id,0) AS last_id,
                max(m.id) AS newest FROM chats c JOIN messages m ON m.chat_id=c.id AND m.role='user'
                LEFT JOIN curator_state s ON s.chat_id=c.id
                GROUP BY c.id HAVING newest>last_id
                ORDER BY coalesce(s.processed,0) ASC,c.created ASC,c.id ASC LIMIT 1""").fetchone()

    def select_model(self,preferred=""):
        try:
            models=self.provider.models()
        except Exception:
            return None
        if not models: return None
        def general(model):
            name=model.casefold()
            return not any(tag in name for tag in ("embed","vision","vl","llava","minicpm-v","moondream"))
        if preferred in models and general(preferred): return preferred
        return next((model for model in models if general(model)),None)

    def process_one(self, *, background=False):
        if background: self.policy.check()
        row=self._pending_chat()
        if not row: return False
        chat=self.store.get(row["id"],include_messages=False)
        try: persona_id,persona_name=self.store.memory_write_scope(chat)
        except ValueError:
            # Disabled/unconfigured memory is an explicit opt-out, not an error.
            with self.store.connect() as db:
                db.execute("INSERT INTO curator_state(chat_id,last_message_id,processed) VALUES(?,?,?) ON CONFLICT(chat_id) DO UPDATE SET last_message_id=excluded.last_message_id,processed=excluded.processed",(row["id"],row["newest"],time.time()))
            return True
        # Process the oldest unreviewed slice first. Keep a few preceding turns
        # as context, so a short confirmation can be interpreted safely.
        with self.store.connect() as db:
            context=db.execute("SELECT id,role,content FROM messages WHERE chat_id=? AND id<=? ORDER BY id DESC LIMIT 8",(row["id"],row["last_id"])).fetchall()
            fresh=db.execute("SELECT id,role,content FROM messages WHERE chat_id=? AND id>? ORDER BY id LIMIT ?",(row["id"],row["last_id"],MAX_MESSAGES-8)).fetchall()
        messages=[dict(item) for item in reversed(context)]+[dict(item) for item in fresh]
        user_ids=[m["id"] for m in fresh if m["role"]=="user"]
        newest=max(user_ids,default=row["last_id"])
        if newest<=row["last_id"]: return False
        model=self.select_model(row["model"])
        factory=(lambda tag, msgs: self.policy.stream(self.provider,tag,msgs,budget=2048,stopped=self.stop_event.is_set)) if background else None
        candidates=curate(self.provider if model else None,model,messages,stream_factory=factory)
        if background:
            self.policy.check()
            if self.stop_event.is_set(): raise BackgroundDeferred("Stopped")
        added=0
        for item in candidates:
            if item["source_message_id"]<=row["last_id"]: continue
            result=self.store.suggest_memory(
                item["content"],item["category"],row["id"],persona_id,persona_name,
                item["fact_key"],chat.get("project_id"),item["source_message_id"],
                item["evidence_quote"],item["confidence"],item["origin"]
            )
            added+=bool(result)
        with self.store.connect() as db:
            db.execute("INSERT INTO curator_state(chat_id,last_message_id,processed) VALUES(?,?,?) ON CONFLICT(chat_id) DO UPDATE SET last_message_id=excluded.last_message_id,processed=excluded.processed",(row["id"],newest,time.time()))
        self.processed+=1; self.suggested+=added; self.error=""
        return True

    def status(self):
        with self.store.connect() as db:
            pending=db.execute("""SELECT count(*) FROM (SELECT c.id,max(m.id) newest,coalesce(s.last_message_id,0) last_id
                FROM chats c JOIN messages m ON m.chat_id=c.id AND m.role='user'
                LEFT JOIN curator_state s ON s.chat_id=c.id GROUP BY c.id HAVING newest>last_id)""").fetchone()[0]
        return {"pending_chats":pending,"processed":self.processed,"suggested":self.suggested,"error":self.error}

    def _run(self):
        import time,threading
        while not self.stop_event.is_set():
            wait=4
            if self.policy.ready() and self.lock.acquire(blocking=False):
                try:
                    if not self.stop_event.is_set() and self.policy.ready():
                        wait=1 if self.process_one(background=True) else 5
                except BackgroundDeferred: wait=5
                except Exception as exc:
                    self.error=str(exc)[:240]; wait=20
                finally: self.lock.release()
            self.wake_event.wait(wait); self.wake_event.clear()