"""Safe, idempotent importer for OpenAI ChatGPT data exports."""
import hashlib
import io
import json
import math
import re
import sqlite3
import time
import zipfile
from datetime import datetime
from uuid import uuid4

from .storage import Store

MAX_UPLOAD = 128 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 5000
MAX_UNCOMPRESSED = 512 * 1024 * 1024
MAX_CONVERSATIONS = 20000
MAX_MESSAGES = 100000
MAX_MESSAGE_CHARS = 1_000_000
SOURCE = "chatgpt"


def _decode_json(raw):
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("\u041d\u0435\u043a\u043e\u0440\u0440\u0435\u043a\u0442\u043d\u044b\u0439 JSON \u044d\u043a\u0441\u043f\u043e\u0440\u0442\u0430 ChatGPT") from exc
    if isinstance(data, dict):
        data = data.get("conversations")
    if not isinstance(data, list):
        raise ValueError("\u041e\u0436\u0438\u0434\u0430\u043b\u0441\u044f \u0444\u0430\u0439\u043b \u044d\u043a\u0441\u043f\u043e\u0440\u0442\u0430 \u0434\u0438\u0430\u043b\u043e\u0433\u043e\u0432 ChatGPT")
    return data


def _read_json(payload):
    if isinstance(payload, (list, tuple)):
        if not payload or len(payload) > 100 or any(not isinstance(item, (bytes, bytearray)) for item in payload):
            raise ValueError("\u041d\u0435\u043a\u043e\u0440\u0440\u0435\u043a\u0442\u043d\u044b\u0439 \u043d\u0430\u0431\u043e\u0440 JSON-\u0444\u0430\u0439\u043b\u043e\u0432")
        if sum(len(item) for item in payload) > MAX_UPLOAD:
            raise ValueError("\u0421\u0443\u043c\u043c\u0430\u0440\u043d\u044b\u0439 \u0440\u0430\u0437\u043c\u0435\u0440 \u044d\u043a\u0441\u043f\u043e\u0440\u0442\u0430 \u043f\u0440\u0435\u0432\u044b\u0448\u0430\u0435\u0442 \u043b\u0438\u043c\u0438\u0442")
        result = []
        for item in payload:
            result.extend(_read_json(item))
            if len(result) > MAX_CONVERSATIONS:
                raise ValueError("\u042d\u043a\u0441\u043f\u043e\u0440\u0442 \u0441\u043e\u0434\u0435\u0440\u0436\u0438\u0442 \u0441\u043b\u0438\u0448\u043a\u043e\u043c \u043c\u043d\u043e\u0433\u043e \u0434\u0438\u0430\u043b\u043e\u0433\u043e\u0432")
        return result
    if not isinstance(payload, (bytes, bytearray)) or not payload or len(payload) > MAX_UPLOAD:
        raise ValueError("\u041d\u0435\u043a\u043e\u0440\u0440\u0435\u043a\u0442\u043d\u044b\u0439 \u0440\u0430\u0437\u043c\u0435\u0440 \u044d\u043a\u0441\u043f\u043e\u0440\u0442\u0430")
    raw = bytes(payload)
    if zipfile.is_zipfile(io.BytesIO(raw)):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ARCHIVE_ENTRIES:
                raise ValueError("\u0412 \u0430\u0440\u0445\u0438\u0432\u0435 \u0441\u043b\u0438\u0448\u043a\u043e\u043c \u043c\u043d\u043e\u0433\u043e \u0444\u0430\u0439\u043b\u043e\u0432")
            if sum(item.file_size for item in entries) > MAX_UNCOMPRESSED:
                raise ValueError("\u0420\u0430\u0441\u043f\u0430\u043a\u043e\u0432\u0430\u043d\u043d\u044b\u0439 \u0430\u0440\u0445\u0438\u0432 \u043f\u0440\u0435\u0432\u044b\u0448\u0430\u0435\u0442 \u043b\u0438\u043c\u0438\u0442 \u0440\u0430\u0437\u043c\u0435\u0440\u0430")
            candidates = []
            for item in entries:
                basename = item.filename.replace("\\", "/").split("/")[-1]
                if re.fullmatch(r"conversations(?:[-_]\d+)?\.json", basename, re.IGNORECASE):
                    candidates.append(item)
            exact = [item for item in candidates
                     if item.filename.replace("\\", "/").split("/")[-1].lower() == "conversations.json"]
            if exact:
                candidates = [min(exact, key=lambda value: (value.filename.count("/"), len(value.filename)))]
            else:
                candidates.sort(key=lambda value: value.filename.lower())
            if not candidates:
                raise ValueError("\u0412 \u044d\u043a\u0441\u043f\u043e\u0440\u0442\u0435 ChatGPT \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d conversations.json \u0438\u043b\u0438 \u043f\u0440\u043e\u043d\u0443\u043c\u0435\u0440\u043e\u0432\u0430\u043d\u043d\u044b\u0435 JSON-\u0447\u0430\u0441\u0442\u0438")
            result, total_json = [], 0
            for item in candidates:
                mode = (item.external_attr >> 16) & 0o170000
                if mode == 0o120000 or item.file_size > MAX_UPLOAD:
                    raise ValueError("\u041d\u0435\u0431\u0435\u0437\u043e\u043f\u0430\u0441\u043d\u044b\u0439 \u044d\u043b\u0435\u043c\u0435\u043d\u0442 \u044d\u043a\u0441\u043f\u043e\u0440\u0442\u0430")
                if item.compress_size and item.file_size / item.compress_size > 200:
                    raise ValueError("\u041d\u0435\u0431\u0435\u0437\u043e\u043f\u0430\u0441\u043d\u044b\u0439 \u043a\u043e\u044d\u0444\u0444\u0438\u0446\u0438\u0435\u043d\u0442 \u0441\u0436\u0430\u0442\u0438\u044f \u0430\u0440\u0445\u0438\u0432\u0430")
                part = archive.read(item)
                total_json += len(part)
                if total_json > MAX_UPLOAD:
                    raise ValueError("\u0421\u0443\u043c\u043c\u0430\u0440\u043d\u044b\u0439 \u0440\u0430\u0437\u043c\u0435\u0440 JSON-\u0447\u0430\u0441\u0442\u0435\u0439 \u043f\u0440\u0435\u0432\u044b\u0448\u0430\u0435\u0442 \u043b\u0438\u043c\u0438\u0442")
                result.extend(_decode_json(part))
                if len(result) > MAX_CONVERSATIONS:
                    raise ValueError("\u042d\u043a\u0441\u043f\u043e\u0440\u0442 \u0441\u043e\u0434\u0435\u0440\u0436\u0438\u0442 \u0441\u043b\u0438\u0448\u043a\u043e\u043c \u043c\u043d\u043e\u0433\u043e \u0434\u0438\u0430\u043b\u043e\u0433\u043e\u0432")
            return result
    return _decode_json(raw)


def _timestamp(value, fallback):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    return float(fallback)


def _part_text(part):
    if isinstance(part, str):
        return part
    if not isinstance(part, dict):
        return ""
    for key in ("text", "caption", "alt_text"):
        value = part.get(key)
        if isinstance(value, str) and value.strip():
            return value
    if part.get("asset_pointer") or part.get("image_url") or "image" in str(part.get("content_type", "")).lower():
        return "[ChatGPT image attachment; binary not imported]"
    if part.get("file_name") or part.get("file_id"):
        name = part.get("file_name") or part.get("file_id")
        return "[ChatGPT file attachment: " + str(name)[:200] + "; binary not imported]"
    return ""


def _message_text(message):
    content = message.get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, dict):
        parts = content.get("parts")
        if isinstance(parts, list):
            text = "\n".join(value for value in (_part_text(part) for part in parts) if value.strip())
        else:
            text = _part_text(content)
    else:
        text = ""
    text = text.strip()
    if len(text) > MAX_MESSAGE_CHARS:
        text = text[:MAX_MESSAGE_CHARS] + "\n[Message truncated at import size limit]"
    return text


def _active_path(conversation):
    mapping = conversation.get("mapping")
    if not isinstance(mapping, dict) or not mapping:
        messages = conversation.get("messages")
        return messages if isinstance(messages, list) else []
    current = conversation.get("current_node")
    if current not in mapping:
        parents = {node.get("parent") for node in mapping.values() if isinstance(node, dict)}
        leaves = [key for key, node in mapping.items()
                  if isinstance(node, dict) and key not in parents]
        if leaves:
            current = max(leaves, key=lambda key: _timestamp(
                ((mapping[key].get("message") or {}).get("create_time")), 0))
    path, seen = [], set()
    while current in mapping and current not in seen and len(path) < MAX_MESSAGES:
        seen.add(current)
        node = mapping[current]
        if not isinstance(node, dict):
            break
        message = node.get("message")
        if isinstance(message, dict):
            path.append(message)
        current = node.get("parent")
    if path:
        path.reverse()
        return path
    fallback = [node.get("message") for node in mapping.values()
                if isinstance(node, dict) and isinstance(node.get("message"), dict)]
    return sorted(fallback, key=lambda item: _timestamp(item.get("create_time"), 0))[:MAX_MESSAGES]


def _parse_conversation(raw, index):
    if not isinstance(raw, dict):
        raise ValueError("\u0417\u0430\u043f\u0438\u0441\u044c \u0434\u0438\u0430\u043b\u043e\u0433\u0430 \u043d\u0435 \u044f\u0432\u043b\u044f\u0435\u0442\u0441\u044f \u043e\u0431\u044a\u0435\u043a\u0442\u043e\u043c")
    external_id = raw.get("id") or raw.get("conversation_id")
    if not isinstance(external_id, str) or not external_id.strip():
        external_id = hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    external_id = external_id[:200]
    created = _timestamp(raw.get("create_time"), time.time())
    messages = []
    seen = set()
    truncated = 0
    for item in _active_path(raw):
        if not isinstance(item, dict):
            continue
        author = item.get("author") or {}
        role = author.get("role") if isinstance(author, dict) else None
        if role not in {"user", "assistant"}:
            continue
        message_id = item.get("id")
        if message_id and message_id in seen:
            continue
        if message_id:
            seen.add(message_id)
        content = _message_text(item)
        if not content:
            continue
        if len(content) >= MAX_MESSAGE_CHARS:
            truncated += 1
        messages.append({
            "role": role,
            "content": content,
            "created": _timestamp(item.get("create_time"), created + len(messages) * 0.001),
        })
        if len(messages) > MAX_MESSAGES:
            raise ValueError("\u0414\u0438\u0430\u043b\u043e\u0433 \u0441\u043e\u0434\u0435\u0440\u0436\u0438\u0442 \u0441\u043b\u0438\u0448\u043a\u043e\u043c \u043c\u043d\u043e\u0433\u043e \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0439")
    if not messages:
        raise ValueError("\u0412 \u0434\u0438\u0430\u043b\u043e\u0433\u0435 \u043d\u0435\u0442 \u0438\u043c\u043f\u043e\u0440\u0442\u0438\u0440\u0443\u0435\u043c\u044b\u0445 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0439 \u043f\u043e\u043b\u044c\u0437\u043e\u0432\u0430\u0442\u0435\u043b\u044f \u0438\u043b\u0438 \u0430\u0441\u0441\u0438\u0441\u0442\u0435\u043d\u0442\u0430")
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        title = next((item["content"] for item in messages if item["role"] == "user"), "Imported ChatGPT chat")
    title = " ".join(title.split())[:180] or "Imported ChatGPT chat"
    updated = _timestamp(raw.get("update_time"), max(item["created"] for item in messages))
    digest = hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return {"external_id": external_id, "title": title, "created": created,
            "updated": max(updated, max(item["created"] for item in messages)),
            "messages": messages, "content_hash": digest, "truncated": truncated, "index": index}


def parse_chatgpt_export(payload):
    raw = _read_json(payload)
    parsed, errors, total_truncated, attachment_placeholders = [], [], 0, 0
    total_messages = 0
    for index, item in enumerate(raw):
        try:
            conversation = _parse_conversation(item, index)
        except (ValueError, TypeError, KeyError) as exc:
            errors.append({"index": index, "error": str(exc)[:240]})
            continue
        parsed.append(conversation)
        total_messages += len(conversation["messages"])
        total_truncated += conversation["truncated"]
        attachment_placeholders += sum(item["content"].count("[ChatGPT image attachment") +
                                       item["content"].count("[ChatGPT file attachment")
                                       for item in conversation["messages"])
        if total_messages > MAX_MESSAGES:
            raise ValueError("\u042d\u043a\u0441\u043f\u043e\u0440\u0442 \u0441\u043e\u0434\u0435\u0440\u0436\u0438\u0442 \u0441\u043b\u0438\u0448\u043a\u043e\u043c \u043c\u043d\u043e\u0433\u043e \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0439")
    if not parsed:
        raise ValueError("\u041d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u043e \u0434\u0438\u0430\u043b\u043e\u0433\u043e\u0432 \u0434\u043b\u044f \u0438\u043c\u043f\u043e\u0440\u0442\u0430")
    return {"conversations": parsed, "errors": errors,
            "messages": total_messages, "truncated_messages": total_truncated,
            "attachment_placeholders": attachment_placeholders}


def preview_chatgpt_export(payload, store=None):
    parsed = parse_chatgpt_export(payload)
    result = {"conversations": len(parsed["conversations"]), "messages": parsed["messages"],
              "invalid_conversations": len(parsed["errors"]),
              "truncated_messages": parsed["truncated_messages"],
              "attachment_placeholders": parsed["attachment_placeholders"],
              "errors": parsed["errors"][:10]}
    if store is not None:
        ids = [item["external_id"] for item in parsed["conversations"]]
        with store.connect() as db:
            result["already_imported"] = sum(1 for external_id in ids if db.execute(
                "SELECT 1 FROM imported_conversations WHERE source=? AND external_id=?",
                (SOURCE, external_id)).fetchone())
    return result


def import_chatgpt_export(store, payload):
    parsed = parse_chatgpt_export(payload)
    imported = skipped = changed = message_count = 0
    now = time.time()
    for conversation in parsed["conversations"]:
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT content_hash FROM imported_conversations WHERE source=? AND external_id=?",
                                  (SOURCE, conversation["external_id"])).fetchone()
            if existing:
                skipped += 1
                if existing["content_hash"] != conversation["content_hash"]:
                    changed += 1
                continue
            profile = db.execute("SELECT * FROM persona_profiles WHERE is_default=1").fetchone()
            chat_id = uuid4().hex
            if profile:
                model, persona, profile_id = profile["model"], profile["persona"], profile["id"]
                persona_name, memory_mode = profile["name"], profile["memory_mode"]
            else:
                model, persona, profile_id = "", "", None
                persona_name, memory_mode = "EIDRUM", "shared"
            chat = {"id": chat_id, "persona_profile_id": profile_id,
                    "persona_name": persona_name, "memory_mode": memory_mode}
            scope = Store.recall_scope(chat)
            db.execute("""INSERT INTO chats(id,title,model,persona,created,updated,persona_profile_id,
                persona_name,memory_mode,project_id) VALUES(?,?,?,?,?,?,?,?,?,NULL)""",
                (chat_id, conversation["title"], model, persona, conversation["created"],
                 conversation["updated"], profile_id, persona_name, memory_mode))
            for message in conversation["messages"]:
                speaker = "ChatGPT" if message["role"] == "assistant" else ""
                db.execute("""INSERT INTO messages(chat_id,role,content,created,attachments,persona_name,
                    recall_scope,document_sources,summary_sources,recall_links,memory_conflicts)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (chat_id, message["role"], message["content"], message["created"], "[]", speaker,
                     scope, "[]", "[]", "[]", "[]"))
            db.execute("""INSERT INTO imported_conversations(source,external_id,chat_id,content_hash,imported_at,message_count)
                VALUES(?,?,?,?,?,?)""",
                (SOURCE, conversation["external_id"], chat_id, conversation["content_hash"], now,
                 len(conversation["messages"])))
            imported += 1
            message_count += len(conversation["messages"])
    return {"imported_chats": imported, "imported_messages": message_count,
            "skipped_chats": skipped, "changed_exports": changed,
            "invalid_conversations": len(parsed["errors"]),
            "truncated_messages": parsed["truncated_messages"],
            "attachment_placeholders": parsed["attachment_placeholders"],
            "errors": parsed["errors"][:10]}
