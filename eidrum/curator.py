"""Evidence-grounded, model-assisted memory curation."""
import json
import re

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
- Prefer durable preferences, stable profile details, project goals/constraints, explicit decisions, recurring workflows and unresolved commitments.
- Extract assertions, not topics. A question about a subject is NOT evidence that the user likes it, chose it, or wants it. Skip questions and requests for information unless the user explicitly states a durable goal or constraint.
- Never write meta-summaries such as "User is asking about...", "User is interested in..." or "User wants to know...". Store the underlying user-stated fact or skip it.
- Skip greetings, one-off questions, temporary states, speculation, assistant-generated claims, inferred identity, and anything uncertain.
- Never extract passwords, credentials, API keys, health/medical details, sexual details, religion, political views, financial account data or other sensitive personal data.
- Do not turn a single purchase or passing curiosity into a lasting preference. Do not duplicate facts already stated in the transcript.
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
        if not isinstance(quote, str) or not 8 <= len(quote.strip()) <= 500:
            continue
        if _normalized(quote) not in _normalized(sources[mid]):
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


def curate(provider, model, messages):
    """Run one bounded local extraction pass and validate every citation."""
    source_text, sources = transcript(messages)
    if not source_text or not sources:
        return []
    prompt = "Analyze this conversation excerpt. Message IDs and roles are part of the evidence.\n\n" + source_text
    stream = provider.stream(model, [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ])
    chunks = []
    try:
        for chunk in stream:
            message = chunk.get("message", {})
            if message.get("content"):
                chunks.append(message["content"])
            if chunk.get("done"):
                break
    finally:
        stream.close()
    return validate_candidates(_json_payload("".join(chunks)), sources)
