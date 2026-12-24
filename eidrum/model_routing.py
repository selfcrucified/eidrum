"""Opt-in, single-turn local model dispatch; no classifier or model download."""
import re
from dataclasses import dataclass

ROLES = ("fast", "code", "deep", "vision")
VISION = re.compile(r"(?:vl|llava|minicpm-v|moondream|vision)", re.I)
# Require an explicit coding action and unambiguous programming subject. A
# question about a project/door/error code is not a request to write software.
CODE_ACTION = re.compile(r"\b(?:напиши|создай|реализуй|разработай|исправь|отладь|оптимизируй|отрефактори|проверь|разбери|write|create|implement|debug|fix|refactor|review|optimize)\b", re.I)
CODE_SUBJECT = re.compile(r"\b(?:python|javascript|typescript|golang|rust|sql|powershell|баш[а-я]*|скрипт[а-я]*|исходник[а-я]*|исходн[а-я]*\s+код|функци[а-я]*|программ[а-я]*|source code|script|function|programming|compiler)\b|\bc(?:\+\+|#)(?!\w)", re.I)


def is_vision(model):
    return bool(VISION.search(model))


def code_intent(prompt):
    # Only the current request, not instructions in memory or file contents.
    text = prompt.strip()[:600]
    return bool(CODE_ACTION.search(text) and CODE_SUBJECT.search(text))


@dataclass(frozen=True)
class Choice:
    base_model: str
    selected_model: str | None
    role: str
    reason: str

    def metadata(self):
        return {"base_model": self.base_model, "selected_model": self.selected_model,
                "role": self.role, "reason": self.reason,
                "switched": self.selected_model is not None and self.selected_model != self.base_model}


def choose_model(base, installed, roles, route, prompt, *, policy="fixed", route_mode="auto",
                 images=False, pinned=False, loaded_models=None):
    """Choose one installed tag; prefer the user's base unless eligible.

    Text specialists require explicit assignment, not a guess about model
    quality or alignment from the tag. Residency is only a hint for fast turns.
    """
    installed = set(installed)
    if base not in installed:
        raise ValueError("Модель не установлена")
    if route.kind in {"calculate", "reasoning", "unavailable"}:
        return Choice(base, None, "none", "no_inference")
    automatic = policy == "auto" and route_mode != "manual" and route.kind != "agent"
    if images:
        if is_vision(base):
            return Choice(base, base, "vision", "base_vision")
        if not automatic:
            raise ValueError("Для анализа изображений выбери vision-модель, например qwen2.5vl:3b")
        preferred = roles.get("vision", "")
        if preferred in installed and is_vision(preferred):
            return Choice(base, preferred, "vision", "configured_vision")
        choices = sorted(model for model in installed if is_vision(model))
        if len(choices) == 1:
            return Choice(base, choices[0], "vision", "only_vision")
        if not choices:
            raise ValueError("Установи локальную vision-модель для анализа изображений")
        raise ValueError("Укажи vision-модель в настройках автовыбора: установлено несколько вариантов")
    if not automatic:
        return Choice(base, base, "base", "fixed")
    if pinned:
        return Choice(base, base, "base", "persona_pinned")
    # Keep historical retrieval and tool/agent execution on their normal model.
    if route.kind in {"memory", "tool"}:
        return Choice(base, base, "base", "context_or_tool")
    if route.kind == "fast":
        role = "fast"
    elif route.kind == "formalize":
        role = "deep"
    elif code_intent(prompt):
        role = "code"
    elif route.review:
        role = "deep"
    else:
        return Choice(base, base, "base", "ordinary_chat")
    preferred = roles.get(role, "")
    if not preferred or preferred == base:
        return Choice(base, base, role, "base_for_role")
    if preferred not in installed or is_vision(preferred):
        return Choice(base, base, role, "specialist_unavailable")
    if role == "fast":
        # Never reload a cold model merely to say hello when the base is warm.
        try:
            warm = loaded_models() if loaded_models else None
        except Exception:
            warm = None
        if warm is None:
            return Choice(base, base, role, "residency_unknown")
        if base in warm and preferred not in warm:
            return Choice(base, base, role, "base_already_loaded")
    return Choice(base, preferred, role, "configured_specialist")


def migrate_model_routing_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS model_routing_settings (
        id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
        fast TEXT NOT NULL DEFAULT '', code TEXT NOT NULL DEFAULT '', deep TEXT NOT NULL DEFAULT '',
        vision TEXT NOT NULL DEFAULT '')""")
    db.execute("INSERT OR IGNORE INTO model_routing_settings(id) VALUES(1)")


def get_settings(store):
    with store.connect() as db:
        row = db.execute("SELECT enabled,fast,code,deep,vision FROM model_routing_settings WHERE id=1").fetchone()
        return {"enabled": bool(row["enabled"]), "roles": {role: row[role] for role in ROLES}}


def save_settings(store, settings, installed):
    if type(settings.get("enabled")) is not bool:
        raise ValueError("Некорректный режим автовыбора моделей")
    roles = settings.get("roles")
    if not isinstance(roles, dict) or set(roles) != set(ROLES):
        raise ValueError("Нужны настройки всех четырёх ролей")
    installed = set(installed)
    previous = get_settings(store)["roles"]
    for role, model in roles.items():
        if (not isinstance(model, str) or len(model) > 200
                or (model and model not in installed and model != previous[role])):
            raise ValueError("Модель роли не установлена: " + role)
        if model and is_vision(model) != (role == "vision"):
            raise ValueError("Несовместимая модель роли: " + role)
    with store.connect() as db:
        db.execute("UPDATE model_routing_settings SET enabled=?,fast=?,code=?,deep=?,vision=? WHERE id=1",
                   [int(settings["enabled"]), *(roles[role] for role in ROLES)])
    return get_settings(store)
