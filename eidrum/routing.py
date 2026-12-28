"""Conservative CPU-only strategy selection for a single chat turn.

Rules never grant the ordinary chat model the agent's tool schema. Exact,
explicit read requests may trigger one fixed, allowlisted preflight. There is
no classifier inference, model reload, or unrestricted automatic agent loop.
"""
from dataclasses import dataclass, field
import re

from .review import wants_review
from .reasoning import solve_prompt
from .formalization import candidate as formalization_candidate

FAST = re.compile(r"(?:привет(?:ик)?|здравствуй(?:те)?|доброе утро|добрый (?:день|вечер)|спасибо(?: большое)?|благодарю|hey|hello|hi|thanks|thank you)[!. ]*", re.I)
MEMORY = re.compile(r"\b(?:помнишь|вспомни|из (?:прошлых|старых|предыдущих) (?:чатов|диалогов)|"
                    r"мы (?:ранее|раньше) обсуждали|в предыдущем чате|recall|remember what we|previous chat)\b", re.I)
DEEP = re.compile(r"\b(?:подумай (?:глубже|хорошенько|тщательно)|проведи (?:тщательный|глубокий|детальный) анализ|"
                  r"разбери (?:подробно|пошагово|тщательно)|проанализируй (?:подробно|пошагово|тщательно)|"
                  r"найди (?:ошибки|противоречия) в (?:рассуждении|выводах|расч[её]тах)|"
                  r"сравни\b.{0,220}\b(?:риск\w*|компромисс\w*|плюсы и минусы|преимуществ\w* и недостатк\w*)|"
                  r"think (?:carefully|deeply)|reason step by step|analyze (?:in depth|carefully)|"
                   r"\u043e\u0431\u044a\u044f\u0441\u043d\u0438\s+(?:\u043f\u043e\u0447\u0435\u043c\u0443|\u043f\u0440\u0438\u0447\u0438\u043d\u0443)|\u0440\u0430\u0437\u0431\u0435\u0440\u0438\s+(?:\u0441\u0438\u0442\u0443\u0430\u0446\u0438\u044e|\u0437\u0430\u0434\u0430\u0447\u0443|\u0432\u0430\u0440\u0438\u0430\u043d\u0442\u044b)|"
                   r"\u0441\u043e\u0441\u0442\u0430\u0432\u044c\s+(?:\u043f\u043e\u0434\u0440\u043e\u0431\u043d\u044b\u0439\s+)?\u043f\u043b\u0430\u043d|\u043f\u043e\u0448\u0430\u0433\u043e\u0432\u043e|\u043d\u0430\u0439\u0434\u0438\s+\u043f\u0440\u0438\u0447\u0438\u043d\u044b|"
                   r"\u043e\u0446\u0435\u043d\u0438\s+(?:\u0440\u0438\u0441\u043a\u0438|\u043f\u043e\u0441\u043b\u0435\u0434\u0441\u0442\u0432\u0438\u044f|\u0432\u0430\u0440\u0438\u0430\u043d\u0442\u044b)|\u0441\u0434\u0435\u043b\u0430\u0439\s+\u0432\u044b\u0432\u043e\u0434\u044b)\b", re.I | re.S)
NO_REVIEW = re.compile(r"\b(?:без (?:самопроверки|проверки ответа)|не перепроверяй|не проверяй (?:себя|ответ)|"
                       r"no self[- ]review|do not double[- ]check)\b", re.I)
CALC = re.compile(r"(?:посчитай|вычисли|рассчитай|сколько будет|calculate|compute|what is)\s*[:=]?\s*([0-9+*/().%\- \t]{1,160})\s*\??", re.I)
STATUS = re.compile(r"(?:проверь|покажи|получи)\s+(?:текущ(?:ее|ие|ую)\s+)?(?:состояние|загрузку|ресурсы|статус)\s+(?:моего\s+|этого\s+|локального\s+)?(?:пк|компьютера|системы)[?!. ]*|(?:show|check)\s+(?:my\s+|local\s+)?(?:pc|computer|system)\s+(?:status|resources)[?!. ]*", re.I)
PROCESSES = re.compile(r"(?:покажи|выведи)\s+(?:(?:топ|список)\s+)?(?:запущенных\s+)?процесс(?:ы|ов)\s+(?:на\s+)?(?:мо[её]м\s+|этом\s+|моего\s+|этого\s+)?(?:пк|компьютере|компьютера)[?!. ]*|(?:show|list)\s+(?:running\s+)?processes\s+on\s+(?:my|this)\s+(?:pc|computer)[?!. ]*", re.I)
SOURCE = re.compile(r"""(?:найди|поищи)\s+в\s+(?:исходниках|коде)\s+(?:проекта\s+)?["']([^"'\r\n]{2,100})["'][?!. ]*|(?:find|search for)\s+["']([^"'\r\n]{2,100})["']\s+in\s+(?:the\s+)?(?:project\s+)?(?:source|code)[?!. ]*""", re.I)
FILE = re.compile(r"""(?:прочитай|открой)\s+файл\s+проекта\s+([\w./\\-]{1,240})[?! ]*|read\s+(?:the\s+)?project\s+file\s+([\w./\\-]{1,240})[?! ]*""", re.I)
# Deliberately limited to unambiguous live sensor/weather questions with no
# source available; not generic "current" questions about saved project facts.
LIVE_UNAVAILABLE = re.compile(r"(?:какая|каков[ао]?)\s+(?:сейчас\s+)?(?:точная\s+|текущая\s+)?температура\s+(?:сейчас\s+)?(?:в (?:моей|мо[её]м) (?:комнате|кухне|квартире|доме)|на (?:моей\s+)?кухне|у меня (?:на кухне|в комнате|дома))[?!. ]*|what is the (?:exact )?current temperature in my (?:kitchen|room|house|apartment)[?!. ]*|какая (?:сейчас|сегодня) погода (?:в|на) [\w -]{2,100}[?!. ]*", re.I)

AUTO_TOOL_NAMES = frozenset({"calculate", "get_system_status", "list_processes", "search_project_files", "read_project_file"})


@dataclass(frozen=True)
class Route:
    kind: str = "chat"
    reason: str = "ordinary_chat"
    review: bool = False
    memory: str = "standard"
    tool: str = ""
    arguments: dict = field(default_factory=dict)

    def metadata(self):
        return {"kind": self.kind, "reason": self.reason, "memory": self.memory,
                "review_requested": self.review}


def choose_route(prompt, mode="auto", review_mode="auto", *, agent=False, attachments=False,
                 memory_intent=False, memory_enabled=True):
    """Plan a turn from the user's current text, never from retrieved content."""
    text = prompt.strip()
    explicit_review = wants_review(review_mode, text)
    if review_mode == "auto" and NO_REVIEW.search(text):
        explicit_review = False
    if agent:
        return Route("agent", "manual_agent", explicit_review)
    if mode == "manual":
        return Route("chat", "manual_chat", explicit_review)

    review = explicit_review or (review_mode == "auto" and bool(DEEP.search(text))
                                 and not NO_REVIEW.search(text))
    focus = memory_enabled and (memory_intent or bool(MEMORY.search(text)))
    memory = "focus" if focus else "standard"

    # A closed task may contain words like "раньше" that accidentally trigger
    # historical retrieval. Only a full, self-contained recognized grammar
    # may override that heuristic; explicit recall requests and attachments
    # are never passed to the symbolic solver.
    if not attachments and not MEMORY.search(text):
        solution = solve_prompt(text)
        if solution is not None:
            return Route("reasoning", solution.rule, False, "skip", "solve_symbolic", solution.result())

    if not attachments and not focus:
        match = CALC.fullmatch(text)
        if match and re.search(r"[+*/%\-]", match[1]) and re.search(r"\d", match[1]):
            return Route("calculate", "exact_arithmetic", False, "skip", "calculate",
                         {"expression": match[1].strip()})
        if LIVE_UNAVAILABLE.fullmatch(text):
            return Route("unavailable", "no_live_source", False, "skip")
        tool, args = "", {}
        if STATUS.fullmatch(text):
            tool = "get_system_status"
        elif PROCESSES.fullmatch(text):
            tool, args = "list_processes", {"limit": 10}
        elif match := SOURCE.fullmatch(text):
            tool, args = "search_project_files", {"query": match[1] or match[2], "limit": 6}
        elif match := FILE.fullmatch(text):
            tool, args = "read_project_file", {"path": match[1] or match[2], "start_line": 1, "line_count": 80}
        if tool:
            return Route("tool", "explicit_read", review, memory, tool, args)
        if not review and FAST.fullmatch(text):
            return Route("fast", "social_turn", False, "skip")
        # Explicit review keeps the existing review pipeline. The one-pass
        # formalizer is for quantitative questions not solved by closed rules.
        if mode == "plan" and not review:
            sources = formalization_candidate(text)
            if sources is not None:
                return Route("formalize", "numeric_plan", False, "standard",
                             "calculate_plan", {"sources": sources})
    if focus:
        return Route("memory", "historical_context", review, memory)
    if review:
        return Route("review", "requested_review" if explicit_review else "complex_request", True, memory)
    return Route("chat", "ordinary_chat", False, memory)


def context_limits(route, recent, facts, recall):
    """Reallocate the same total character budget; never increase it."""
    if route.memory == "local":
        return min(recent, 2600), 0, 0
    if route.memory == "skip":
        return min(recent, 3000), facts, 0
    if route.memory == "focus":
        shift = min(1200, recent // 4)
        return recent - shift, facts, recall + shift
    return recent, facts, recall


def migrate_routing_schema(db):
    if "routing_result" not in {row[1] for row in db.execute("PRAGMA table_info(messages)")}:
        db.execute("ALTER TABLE messages ADD COLUMN routing_result TEXT NOT NULL DEFAULT '{}'")
    from .model_routing import migrate_model_routing_schema
    migrate_model_routing_schema(db)
