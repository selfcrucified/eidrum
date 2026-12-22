"""One-hop, source-backed associative recall over the existing local FTS index.

A shared explicit text anchor is evidence of co-mention, not proof of identity,
causation, or a fact. No external model, graph database or unbounded traversal.
"""
import re
from datetime import datetime

from .recall import keywords, relevance, archive_access

LINK_CHARS = 850
LINK_LIMIT = 2
MAX_ANCHORS = 4
MAX_MATCHES = 24
SOURCE_CHARS = 6000

# Prefer explicit multiword names, quoted labels and technical identifiers.
# An isolated ordinary sentence-initial capital is intentionally not an entity.
QUOTED = re.compile(r'«([^»\n]{3,72})»|"([^"\n]{3,72})"|\x60([^\x60\n]{3,72})\x60')
NAME = re.compile(r'(?<!\w)(?:[А-ЯЁA-Z][а-яёa-z]{2,30})(?:[ \t]+[А-ЯЁA-Z][а-яёa-z]{2,30}){1,2}(?!\w)')
IDENTIFIER = re.compile(r'(?<!\w)(?:[A-Za-zА-Яа-яЁё][\w.-]{2,49})(?!\w)')
TOKEN = re.compile(r'[^\W_]+',re.UNICODE)
FOLLOWUP = re.compile(r"\b(?:а\s+(?:что|когда|где|как|кто|почему|сколько)\s+(?:он|она|они|это|его|её|ее|ему|ей|им)|с\s+(?:ним|ней|ними|этим)|"
                      r"про\s+(?:него|неё|нее|них)|(?:он|она|они|это|этот|эта)\s+(?:решил\w*|сказал\w*|"
                      r"сделал\w*|работает|будет)|what about (?:him|her|it|them))\b",re.I)


def migrate_link_schema(db):
    columns={row["name"] for row in db.execute("PRAGMA table_info(messages)")}
    if "recall_links" not in columns:
        db.execute("ALTER TABLE messages ADD COLUMN recall_links TEXT NOT NULL DEFAULT '[]'")


def _tokens(text):
    return tuple(TOKEN.findall(text.casefold()))


def anchors(text):
    """High-precision strings actually present in source; never inferred aliases."""
    text=text[:SOURCE_CHARS]
    found={}
    def add(value,rank):
        key=_tokens(value)
        if not key or len(key)>5 or any(len(t)>60 for t in key) or len("".join(key))<4:
            return
        if not keywords(value):
            return
        old=found.get(key)
        if old is None or rank>old[1]:
            found[key]=(value,rank)
    for m in QUOTED.finditer(text):
        add(next(x for x in m.groups() if x is not None),5)
    for m in NAME.finditer(text):
        add(m.group(),6)
        parts=m.group().split()
        # A sentence may begin with a capitalized topic ("Ремонт Иван
        # Петров..."). The complete two-word suffix is still a literal
        # co-mention, unlike backing off to the first name alone.
        if len(parts)==3:
            add(" ".join(parts[1:]),5)
    for m in IDENTIFIER.finditer(text):
        v=m.group().strip(".-")
        if not v:
            continue
        if re.search(r"[A-Za-zА-Яа-яЁё]",v) and (
            any(c.isdigit() for c in v) or "_" in v or ("-" in v and any(c.isupper() for c in v)) or
            (v.isupper() and len(v)>=4) or re.search(r"[a-z][A-Z]",v)):
            add(v,4)
        # Single capitalized names are weaker; require non-sentence-initial
        # context and use only when explicitly introduced as a named subject.
        elif re.fullmatch(r"[А-ЯЁA-Z][а-яёa-z]{2,30}",v) and re.search(
            r"(?:мастер|врач|инженер|кот|кошка|имя|зовут|модель|проект|персонаж|named|doctor|engineer)\s+$",
            text[max(0,m.start()-40):m.start()],re.I):
            add(v,3)
    # Do not back off from a full name to just its first name: that would
    # incorrectly associate distinct people who share a common given name.
    found={k:v for k,v in found.items() if not (len(k)==1 and any(
        len(other)>1 and k[0] in other and score>=v[1] for other,(_,score) in found.items()))}
    return sorted(((key,value,rank) for key,(value,rank) in found.items()),
                  key=lambda a:(-a[2],-len(a[0]),-len(a[1])))[:12]


def _match(text,key):
    # Same literal tokens with whitespace/punctuation differences only.
    # No stemming for person names or technical IDs.
    pattern=r"(?<![^\W_])"+r"[\W_]+".join(re.escape(t) for t in key)+r"(?![^\W_])"
    hit=re.search(pattern,text,re.I)
    return hit.span() if hit else None


def _quote(text,key,limit):
    text=" ".join(text.split())
    hit=_match(text,key)
    if not hit:
        return ""
    if len(text)<=limit:
        return text
    if hit[1]-hit[0]+2>limit:
        return ""
    start=max(0,hit[0]-(limit-(hit[1]-hit[0])-2)//2)
    end=min(len(text),start+limit-2)
    return ("…" if start else "")+text[start:end]+("…" if end<len(text) else "")


def _fact_seeds(store,chat,terms):
    if not terms:
        return []
    visible=store.memories_for_chat(chat)
    # Match the precedence of current project facts; personal current keys
    # shadow shared keys in mixed mode. Archived versions are not seeds.
    keyed={}
    unkeyed=[]
    for f in visible:
        if not f["fact_key"]:
            unkeyed.append(f)
            continue
        candidate=(f["project_id"] is not None,f["persona_id"] is not None)
        existing=keyed.get(f["fact_key"])
        if existing is None or candidate>(existing["project_id"] is not None,existing["persona_id"] is not None):
            keyed[f["fact_key"]]=f
    facts=[*keyed.values(),*unkeyed]
    relevant=[f for f in facts if relevance(f["fact_key"]+" "+f["content"],terms)>0]
    relevant.sort(key=lambda f:(-relevance(f["fact_key"]+" "+f["content"],terms),-f["updated"]))
    return [{"kind":"fact","id":f["id"],"content":(f["fact_key"]+": " if f["fact_key"] else "")+f["content"],
             "priority":4} for f in relevant[:3]]


def related_records(store,chat,prompt,terms,records,before_id,recent=(),*,allow_facts=True):
    """Return small one-hop paths whose source AND destination are readable.

    Ordinary recall remains independent. If FTS5 isn't present, skip expansion;
    the existing Unicode fallback still retrieves raw messages.
    """
    if chat.get("memory_mode")=="off":
        return []
    where,params=archive_access(chat,before_id)
    if where=="0":
        return []
    seen={r["id"] for r in records}
    seeds=[]
    with store.connect() as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='message_recall_fts'").fetchone():
            return []
        fields="m.id,m.chat_id,m.role,m.created,m.persona_name,m.content"
        # Ranked direct hits, plus a verified immediately adjacent reply as a
        # bridge (e.g. a user asks about repair; assistant names the mechanic).
        for r in records[:6]:
            row=db.execute("SELECT "+fields+" FROM messages m WHERE m.id=? AND "+where,[r["id"],*params]).fetchone()
            if row is None:
                continue
            row=dict(row)
            if not terms or not relevance(row["content"],terms):
                continue
            seeds.append({**row,"kind":"message","priority":3 if row["role"]=="user" else 2})
            if row["role"]=="user":
                reply=db.execute("SELECT "+fields+" FROM messages m WHERE m.chat_id=? AND m.id>? ORDER BY m.id LIMIT 1",
                                 (row["chat_id"],row["id"])).fetchone()
                if reply and reply["role"]=="assistant" and db.execute(
                    "SELECT 1 FROM messages m WHERE m.id=? AND "+where,[reply["id"],*params]).fetchone():
                    reply=dict(reply)
                    seeds.append({**reply,"kind":"message","priority":1})
        # Anaphoric follow-up: consult only the immediately preceding user turn
        # and its reply already present in the prompt's recent window.
        if FOLLOWUP.search(prompt[:1000]) and before_id is not None:
            last_user=next((x for x in recent[:4] if x["role"]=="user"),None)
            if last_user:
                eligible=[last_user]
                if recent and recent[0]["role"]=="assistant" and recent[0]["id"]>last_user["id"]:
                    eligible.append(recent[0])
                for event in eligible:
                    row=db.execute("SELECT "+fields+" FROM messages m WHERE m.id=? AND m.chat_id=? AND m.id>=?",
                                   (event["id"],chat["id"],before_id)).fetchone()
                    if row:
                        seeds.append({**dict(row),"kind":"message","priority":5 if row["role"]=="user" else 3})
        if allow_facts:
            seeds.extend(_fact_seeds(store,chat,terms))
        # Cap seeds and deduplicate literal anchors. A phrase already in the
        # question is better served by ordinary recall (except follow-ups).
        bridges={}
        question=_tokens(prompt[:SOURCE_CHARS])
        for seed in seeds:
            for key,display,rank in anchors(seed["content"]):
                if any(question[i:i+len(key)]==key for i in range(len(question)-len(key)+1)):
                    continue
                score=rank+seed["priority"]
                old=bridges.get(key)
                if old is None or score>old[0]:
                    bridges[key]=(score,display,seed)
        ranked=sorted(bridges.items(),key=lambda item:-item[1][0])[:MAX_ANCHORS]
        candidates=[]
        for key,(weight,display,seed) in ranked:
            # FTS phrase uses only alphanumeric tokens. Bound common anchors
            # before reading any potentially large source text.
            phrase='"'+" ".join(key)+'"'
            hits=db.execute("SELECT m.id,m.chat_id,m.role,m.created,m.persona_name FROM message_recall_fts JOIN messages m ON m.id=message_recall_fts.rowid"
                            " WHERE message_recall_fts MATCH ? AND "+where+" ORDER BY m.id DESC LIMIT ?",
                            [phrase,*params,MAX_MATCHES+1]).fetchall()
            if len(hits)>MAX_MATCHES:
                continue
            # Prefer another conversation and recent user evidence. Don't
            # repeat direct recall, or repeatedly quote the same conversation.
            for hit in hits:
                if hit["id"] in seen or (seed["kind"]=="message" and hit["id"]==seed["id"]):
                    continue
                row=dict(hit)
                cross=seed["kind"]=="fact" or seed.get("chat_id")!=row["chat_id"]
                # One path in the same source chat is allowed if the linked
                # turn is not just the immediately neighboring response.
                if not cross and abs(seed["id"]-row["id"])<=2:
                    continue
                score=weight+3*int(cross)+int(row["role"]=="user")
                candidates.append((score,row["id"],key,display,seed,row))
        candidates.sort(key=lambda x:(-x[0],-x[1]))
        selected=[]; used_anchors=set(); used_chat=set()
        for _,mid,key,display,seed,row in candidates:
            if mid in seen or key in used_anchors or row["chat_id"] in used_chat:
                continue
            # Materialize only selected, bounded FTS snippets; don't read
            # dozens of huge original messages into memory for candidate rank.
            snippet=db.execute("SELECT substr(snippet(message_recall_fts,0,'','',' … ',36),1,4000) AS content "
                "FROM message_recall_fts JOIN messages m ON m.id=message_recall_fts.rowid "
                "WHERE message_recall_fts MATCH ? AND m.id=? AND "+where,
                ['"'+" ".join(key)+'"',mid,*params]).fetchone()
            if not snippet or not _match(snippet["content"],key):
                continue
            row["content"]=snippet["content"]
            seen.add(mid);used_anchors.add(key);used_chat.add(row["chat_id"])
            selected.append({"anchor":display,"key":key,"source":seed,"target":row})
            if len(selected)>=LINK_LIMIT:
                break
        return selected


def related_lines(paths,budget=LINK_CHARS,evidence=None):
    lines=[]; refs=[]
    for path in paths:
        seed,target,key=path["source"],path["target"],path["key"]
        anchor=path["anchor"][:72]
        source_label=("факт #" if seed["kind"]=="fact" else "запись #")+str(seed["id"])
        if seed["kind"]=="message":
            source_label+=" ("+("Пользователь" if seed["role"]=="user" else (seed["persona_name"] or "Ассистент")[:35])+")"
        date=datetime.fromtimestamp(target["created"]).strftime("%Y-%m-%d")
        speaker="Пользователь" if target["role"]=="user" else (target["persona_name"] or "Ассистент")[:35]
        lead=f"- Совпадение «{anchor}»: {source_label} → запись #{target['id']} ({date}; {speaker}). "
        if budget<len(lead)+100:
            continue
        remaining=budget-len(lead)-46
        source_quote=_quote(seed["content"][:SOURCE_CHARS],key,min(110,remaining//3))
        target_quote=_quote(target["content"],key,min(240,remaining-len(source_quote)))
        if not source_quote or not target_quote:
            continue
        line=lead+"Источник: "+source_quote+" | Связанный фрагмент: "+target_quote
        if len(line)+1>budget:
            continue
        lines.append(line);budget-=len(line)+1
        ref={"anchor":anchor,"source_kind":seed["kind"],"source_id":seed["id"],
             "chat_id":target["chat_id"],"message_id":target["id"]}
        if seed["kind"]=="message":
            ref["source_chat_id"]=seed["chat_id"]
        refs.append(ref)
        if evidence is not None:
            evidence.append({"text":target_quote,"label":"запись #"+str(target["id"]),
                             "chat_id":target["chat_id"],"message_id":target["id"]})
            if seed["kind"]=="message":
                evidence.append({"text":source_quote,"label":"запись #"+str(seed["id"]),
                                 "chat_id":seed["chat_id"],"message_id":seed["id"]})
    return lines,refs
