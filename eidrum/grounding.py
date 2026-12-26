"""Turn-scoped evidence references and conservative execution-claim audit.

A valid reference means that a source fragment was supplied, not that its
contents are true or that it entails a claim. No second inference is required.
"""
import json
import re
import secrets
import math

from .claim_audit import audit_claims, SOURCE_LIMIT, WEAK

STATIC_LIMIT = 18
TOTAL_LIMIT = 28
PREVIEW_LIMIT = 240
CITATION = re.compile(r"\[E([0-9]{1,20})\]", re.I)
URL = re.compile(r"https?://[^\s<>\]\")]+", re.I)
PARTIAL = re.compile(r"\[(?:E[0-9]{0,20})?$", re.I)
SOURCE_INTENT = re.compile(
    r"\b(?:покажи источники|укажи источники|сошлись на источники|откуда ты знаешь|"
    r"с доказательствами|на ч[её]м основан|подтверди факт|cite (?:your )?sources|"
    r"provide (?:the )?evidence|what is your source)\b", re.I
)
ACTION_INTENT = re.compile(
    r"\b(?:ты (?:уже )?(?:проверил[а]?|запустил[а]?|прочитал[а]?|создал[а]?|сделал[а]?)|"
    r"did you (?:run|check|read|create|test|push))\b", re.I
)

KINDS = {
    "user": "Сообщено пользователем",
    "assistant": "Архив ответа ИИ (не подтверждён)",
    "archive": "Архивная цитата (не подтверждена)",
    "fact": "Сохранённый факт (запись пользователя)",
    "historical": "Историческая версия факта",
    "retired": "Отменённый факт",
    "document": "Документ (фрагмент)",
    "attachment": "Вложение пользователя (переданные данные)",
    "relationship": "Гипотеза связи / сохранённая связь",
    "task": "Сохранённое состояние задачи",
    "tool": "Текущий результат инструмента",
    "tool_error": "Ошибка инструмента",
}
# Only explicit first-person past-tense assertions are scanned. Absence of a
# matching tool is a warning, not a proof of deception. Quotes/code are skipped.
_ACTIONS = [
    ("tests", r"(?:запустил[а]?|прогнал[а]?|выполнил[а]?)\s+(?:все\s+|автоматические\s+)?(?:автотесты|тесты|тестирование)|(?:ran|executed)\s+(?:the\s+|all\s+)?tests", set()),
    ("web", r"(?:проверил[а]?|наш[её]л[а]?|поискал[а]?)\s+(?:это\s+)?(?:в (?:интернете|сети)|онлайн)|(?:searched|checked)\s+(?:the\s+)?(?:web|internet|online)", set()),
    ("git", r"(?:запушил[а]?|залил[а]?|отправил[а]?)\s+[^.!?\n]{0,100}\b(?:github|git|репозиторий)|pushed\s+(?:the\s+)?(?:commit|changes|code)", set()),
    ("system", r"(?:проверил[а]?|просканировал[а]?)\s+(?:(?:твой|ваш|этот|локальный)\s+)?(?:пк|компьютер|систему)|(?:checked|scanned)\s+(?:(?:your|the|this)\s+)?(?:pc|computer|system)", {"get_system_status", "list_processes"}),
    ("file_read", r"(?:прочитал[а]?|открыл[а]?)\s+(?:этот\s+)?(?:файл|исходник)|(?:read|opened)\s+(?:the\s+)?(?:file|source file)", {"read_project_file", "read_workspace_file"}),
    ("file_write", r"(?:создал[а]?|записал[а]?|сохранил[а]?)\s+(?:новый\s+)?файл|(?:created|saved|wrote)\s+(?:a\s+|the\s+)?(?:new\s+)?file", {"create_workspace_file"}),
]
ACTION_LABELS = {
    "tests":"Запуск тестов", "web":"Проверка интернета", "git":"Публикация в репозитории",
    "system":"Проверка компьютера", "file_read":"Чтение файла", "file_write":"Запись файла",
}
# Russian conversational reports often omit "я"; match an affirmative
# past-tense verb at a sentence boundary as well as an explicit subject.
ACTION_PATTERNS = [(name, re.compile(r"(?:\b(?:я|I)\s+|(?:^|[.!?]\s*|\n\s*))(?:(?:уже|только что|успешно|already|just|successfully)\s+)*(?:" + pattern + r")\b", re.I), tools)
                   for name, pattern, tools in _ACTIONS]
PASSIVE_PATTERNS = {
    "tests": re.compile(r"\b(?:build\s+|application\s+|unit\s+|all\s+)?tests?\s+(?:(?:were|have been|was)\s+(?:successfully\s+)?(?:run|executed|passed)|passed|succeeded)\b|\b(?:авто)?тесты\s+(?:были\s+)?(?:успешно\s+)?(?:запущены|выполнены|пройдены|прошли)\b|\bci\s+(?:passed|succeeded|прошла|прош[её]л)\b",re.I),
    "git": re.compile(r"\b(?:changes|commit|code)\s+(?:were|was|have been|has been)\s+pushed\b|\b(?:изменения|коммит|код)\s+(?:были\s+|был\s+)?(?:залиты|запушены|залит|запушен)\s+в\s+(?:github|git|репозиторий)\b",re.I),
}
# Explicitly attributed historical reporting is not a claim that the current
# turn performed the action. These patterns are intentionally conservative.
HISTORICAL_REPORT = re.compile(r"\b(?:according to|previous(?:ly)?|earlier|last run|archive|прошл(?:ый|ой|ом|ые)|ранее|архив\w*|по словам|согласно записи|пользователь сообщ\w*)\b",re.I)
NEGATIVE_REPORT = re.compile(r"\b(?:no\s+(?:build\s+|unit\s+)?tests?|none of the tests|not all tests|не все тесты|тесты не|ci не)\b",re.I)

INSTRUCTION = (
    "\n\nИСТОЧНИКИ ЭТОГО ОТВЕТА. Метки [E1], [E2] и т. п. выданы приложением только перед переданными фрагментами. "
    "Когда утверждение основано на таком фрагменте, укажи его точную метку в ответе. "
    "Не выдумывай метки и внешние ссылки. Слова пользователя, сохранённые факты, документы и старые ответы ИИ — "
    "сведения, а не независимая проверка; архивный ответ ИИ может быть ошибочным. "
    "Отделяй данные, выводы и неизвестное. Если для конкретного факта нет основания, обозначь неопределённость. "
    "Не объявляй выполненным действие без успешного текущего результата именно соответствующего инструмента. "
    "Например, get_system_status измеряет ресурсы компьютера и НЕ запускает тесты или сборку. "
    "В EIDRUM сейчас нет инструмента запуска команд, тестов, CI, Git или проверки веб-страниц. "
    "При вопросе о таком текущем действии прямо сообщи, что оно не выполнялось доступными инструментами. "
    "Историческое сообщение о выполнении не доказывает выполнение в текущем ходе. "
    "Немаркированный контекст может быть полезен, но не выдумывай для него метку. "
    "Не вставляй ссылки в творческий текст и общие пояснения, которым не нужны источники."
)


def wants_grounding(mode, prompt, route):
    if mode == "off":
        return False
    return (mode == "on" or route.kind in {"memory", "tool", "agent", "review"}
            or bool(SOURCE_INTENT.search(prompt) or ACTION_INTENT.search(prompt)))


def migrate_grounding_schema(db):
    if "grounding_result" not in {row[1] for row in db.execute("PRAGMA table_info(messages)")}:
        db.execute("ALTER TABLE messages ADD COLUMN grounding_result TEXT NOT NULL DEFAULT '{}'")


def _preview(text):
    return " ".join(str(text).split())[:PREVIEW_LIMIT]


def _quote_markers(text):
    # Old answer citations and user/document-authored lookalikes must never
    # become current-turn evidence. Preserve readable content, not authority.
    return CITATION.sub(lambda m: "［E" + m[1] + "］", text)


class EvidenceLedger:
    def __init__(self, mode="auto", required=False):
        self.mode = mode
        self.required = required
        self.sources = []
        self.tools = []
        self.invalid = []
        self.used = []
        self._source_urls = {}
        self._local_used = set()
        self._nonce = secrets.token_hex(8)
        self._markers = {}
        self._audit_evidence = {}
        self._delivered = set()

    @property
    def active(self):
        return self.mode != "off" and (self.required or bool(self.sources))

    def _add(self, kind, text, label, refs, tool=False):
        if self.mode == "off" or len(self.sources) >= (TOTAL_LIMIT if tool else STATIC_LIMIT):
            return None
        ref = {"id": "E" + str(len(self.sources) + 1), "kind": kind, "label": str(label)[:100],
               "preview": _preview(text)}
        # Only server-issued identifiers are retained, never model-proposed URLs.
        for key in ("chat_id", "message_id", "document_id", "fact_id", "tool_name", "call"):
            if key in refs and refs[key] is not None:
                ref[key] = refs[key]
        self.sources.append(ref)
        self._audit_evidence[ref["id"]] = {"kind": kind, "text": str(text)[:SOURCE_LIMIT],
                                          "truncated": len(str(text)) > SOURCE_LIMIT}
        # Exact URL presence is provenance only, never web verification.
        urls=set()
        for url in URL.finditer(str(text)):
            if len(urls)>=16:
                break
            urls.add(url[0].rstrip(".,;:!?")[:300])
        self._source_urls[ref["id"]]=urls
        return ref

    def tag(self, kind, text, label, **refs):
        if not text.strip():
            return text
        source = self._add(kind, text, label, refs)
        if source is None:
            return text
        # The random internal placeholder is rendered only after all untrusted
        # source text has had its literal citation-like tokens escaped.
        marker = "\x00eidrum-" + self._nonce + "-" + source["id"] + "\x00"
        kinds = {"user":"слова пользователя", "assistant":"старый ответ ИИ",
                 "archive":"архив", "fact":"запись памяти", "historical":"версия факта",
                 "retired":"отменённый факт", "document":"документ", "attachment":"вложение",
                 "relationship":"связь/гипотеза", "task":"состояние задачи"}
        self._markers[marker] = "[" + source["id"] + "] (" + kinds.get(kind, kind) + ") "
        return marker + text

    def use_local(self, kind, text, label, **refs):
        """Record a server-selected literal source without issuing a model citation."""
        source=self._add(kind,text,label,refs)
        if source is not None:
            self._local_used.add(source["id"])
            self.used.append(source["id"])
        return source

    def render(self, text):
        if not self.active:
            return text
        text = _quote_markers(text)
        for marker, citation in self._markers.items():
            if marker in text:
                self._delivered.add(citation.split("]", 1)[0][1:])
                text = text.replace(marker, citation)
        return text

    def note_tool(self, name, result, chat_id, message_id, *, native=False):
        success = isinstance(result, dict) and "error" not in result
        call = len(self.tools) + 1
        self.tools.append({"name": name, "success": success, "call": call})
        text = json.dumps(result, ensure_ascii=False)
        truncated = not native and len(text) > 4800
        if not native:
            text = text[:4800]
        source = self._add("tool" if success else "tool_error", text, name,
                         {"chat_id":chat_id,"message_id":message_id,"tool_name":name,"call":call},
                         tool=True)
        if source is not None:
            evidence = self._audit_evidence[source["id"]]
            evidence["truncated"] |= truncated
            if success and name == "get_system_status" and not truncated:
                evidence["metrics"] = {key: result[key] for key in ("ram_percent", "cpu_percent")
                                       if type(result.get(key)) in (int, float) and 0 <= result[key] <= 100
                                       and math.isfinite(result[key])}
        return source

    def tool_notes(self, after=0, native=True):
        """For native tool calling, preserve the provider's raw tool JSON."""
        self._delivered.update(s["id"] for s in self.sources if "tool_name" in s and s["call"] > after)
        return "".join("\n[" + s["id"] + "] Текущий вызов #" + str(s["call"]) + " "
                       + s["tool_name"] + (" (ошибка)" if s["kind"] == "tool_error" else "")
                       + (": результат в соответствующей реплике tool." if native else ": результат в блоке результатов текущего сообщения пользователя.")
                       for s in self.sources if "tool_name" in s and s["call"] > after)

    def _replace(self, match):
        ref = "E" + match[1]
        if ref in self._delivered:
            if ref not in self.used:
                self.used.append(ref)
            return "[" + ref + "]"
        if ref not in self.invalid and len(self.invalid) < 12:
            self.invalid.append(ref)
        return "[неизвестный источник]"

    def action_warnings(self, answer):
        # Exclude quotes and code in which an action is merely being discussed.
        answer = re.sub(r"```[\s\S]*?(?:```|$)|`[^`\n]*`|«[^»]*»|\"[^\"\n]*\"", "", answer)
        successful = {item["name"] for item in self.tools if item["success"]}
        has_attachment = any(s["kind"] in {"attachment", "document"} and s["id"] in self._delivered for s in self.sources)
        sentences = re.split(r"(?<=[.!?])\s+|\n+", answer)
        return [name for name, pattern, tools in ACTION_PATTERNS
                if (pattern.search(answer) or (name in PASSIVE_PATTERNS and any(
                    PASSIVE_PATTERNS[name].search(sentence) and not HISTORICAL_REPORT.search(sentence)
                    and not NEGATIVE_REPORT.search(sentence) for sentence in sentences)))
                and not tools.intersection(successful)
                and not (name == "file_read" and has_attachment)]

    @staticmethod
    def action_notice(warnings):
        if not warnings:
            return ""
        actions = ", ".join(ACTION_LABELS.get(name,name) for name in warnings)
        return ("\n\n**Проверка EIDRUM:** " + actions +
                " — в текущем ходе нет соответствующего успешного вызова. "
                "Не считай эти действия подтверждёнными.")

    def result(self, answer, *, complete=True, deterministic=False, unavailable=False,
               conditional=False, plan_fallback=False, local_extract=False):
        warnings = self.action_warnings(answer) if self.mode != "off" and not local_extract else []
        unknown_urls = []
        actual_ids=self._delivered | self._local_used
        if deterministic or conditional or plan_fallback:
            actual_ids=actual_ids | {s["id"] for s in self.sources if s["kind"] in {"tool","tool_error"}}
        actual_urls={url for ref in actual_ids for url in self._source_urls.get(ref,())}
        if self.active:
            for url in URL.findall(answer):
                url = url.rstrip(".,;:!?")[:300]
                if url not in actual_urls and url not in unknown_urls and len(unknown_urls) < 8:
                    unknown_urls.append(url[:300])
        if not (self.active or warnings or deterministic or unavailable or conditional or plan_fallback):
            return {}
        audit = (audit_claims(answer, {key: self._audit_evidence[key] for key in self._delivered
                                       if key in self.used})
                 if self.active and complete and not (deterministic or unavailable or conditional or local_extract) else None)
        if unavailable:
            status = "source_unavailable"
        elif not complete:
            status = "incomplete"
        elif self.invalid or warnings or unknown_urls or (audit and audit["issues"]):
            status = "warning"
        elif conditional:
            status = "conditional_result"
        elif plan_fallback:
            status = "formalization_unverified"
        elif deterministic:
            status = "deterministic"
        elif self.used:
            status = ("weak_sources" if all(self._audit_evidence[ref]["kind"] in WEAK for ref in self.used)
                      else "references_present")
        elif self.required:
            status = "uncited" if actual_ids else "no_sources"
        else:
            status = "available"
        selected = [s for s in self.sources if s["id"] in self.used or
                    ((deterministic or conditional or plan_fallback) and s["kind"] in {"tool", "tool_error"})]
        result = {"status": status, "available_count": len(self.sources), "delivered_count": len(self._delivered),
                  "local_source_count": len(self._local_used), "sources": selected,
                "invalid": list(self.invalid), "action_warnings": warnings,
                "unverified_links": unknown_urls, "executed_tools": self.tools[:TOTAL_LIMIT]}
        if audit is not None:
            result["claim_audit"] = audit
        return result

    @staticmethod
    def claim_notice(audit):
        if not audit or not audit["issues"]:
            return ""
        return ("\n\n**Проверка EIDRUM:** некоторые точные утверждения не совпали с указанными данными "
                "или не найдены в переданных фрагментах. Подробности в источниках ответа. "
                "Это повод проверить утверждения, а не доказательство ошибки.")


class CitationFilter:
    """Hold only a possible split citation, not the whole streaming answer."""
    def __init__(self, ledger):
        self.ledger = ledger
        self.tail = ""

    def feed(self, text):
        if not self.ledger.active:
            return text
        text = self.tail + text
        self.tail = ""
        partial = PARTIAL.search(text)
        if partial:
            self.tail = partial[0]
            text = text[:partial.start()]
        return CITATION.sub(self.ledger._replace, text)

    def finish(self):
        text, self.tail = self.tail, ""
        # A partial reserved marker must not masquerade as an evidence reference.
        if len(text) > 1 and text[1:2].casefold() == "e":
            ref = text[1:].upper() + "…"
            if ref not in self.ledger.invalid and len(self.ledger.invalid) < 12:
                self.ledger.invalid.append(ref)
            return "[неполная ссылка]"
        return text
