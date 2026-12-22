"""Small specialist roster for EIDRUM's sequential multi-agent coordinator.

Specialists share one local inference slot. This is deliberate: on 8 GB GPUs,
loading several models concurrently is usually worse than handing off work sequentially.
"""
import re

AGENTS = {
    "coordinator": {
        "name": "Координатор",
        "purpose": "декомпозиция, планирование и сведение результатов",
        "instructions": "Соблюдай цель, дели работу на проверяемые части, отмечай зависимости и не выдумывай выполненные действия."
    },
    "researcher": {
        "name": "Исследователь",
        "purpose": "поиск по материалам проекта, сбор фактов и анализ",
        "instructions": "Отделяй найденные факты от предположений. Указывай конкретные источники и пробелы. Используй чтение и поиск, не выдавай догадки за факты."
    },
    "developer": {
        "name": "Разработчик",
        "purpose": "технические решения, архитектура и подготовка материалов",
        "instructions": "Предлагай небольшие проверяемые изменения. Учитывай существующую архитектуру и ограничения инструментов. Не заявляй, что изменил исходники, если доступна только изолированная запись артефактов."
    },
    "auditor": {
        "name": "Аудитор",
        "purpose": "критическая проверка, риски и поиск противоречий",
        "instructions": "Ищи ошибки, пропуски, неподтверждённые выводы и риски. Не соглашайся автоматически. При недостатке данных требуй доказательства."
    },
    "archivist": {
        "name": "Архивариус",
        "purpose": "структурирование знаний, отчёты и сохранение результатов",
        "instructions": "Своди результаты кратко и структурированно. Сохраняй происхождение фактов, решения, открытые вопросы и точку продолжения."
    },
}

def select_agent_role(step_title):
    """Choose a specialist deterministically from the step wording."""
    text = (step_title or "").lower()
    rules = [
        ("auditor", r"провер|аудит|тест|валидац|ревиз|ошиб|безопас|риск|review|audit|test"),
        ("developer", r"код|реализ|разработ|исправ|интеграц|архитект|программ|внедр|developer|implement|code"),
        ("archivist", r"отч[её]т|документ|сохран|архив|сводк|описан|оформ|документац|report|document"),
        ("researcher", r"найти|поиск|изуч|исслед|собрать|анализ|сравн|извлеч|research|search|analy"),
    ]
    for role, pattern in rules:
        if re.search(pattern, text):
            return role
    return "coordinator"

def resolve_agent_role(step):
    """Use a valid explicit assignment; otherwise route by the step title."""
    role = step.get("assigned_role")
    if isinstance(role, str) and role in AGENTS:
        return role
    return select_agent_role(step.get("title"))


def agent_system_prompt(role, profile_instructions=None):
    agent = AGENTS.get(role, AGENTS["coordinator"])
    instructions = profile_instructions if isinstance(profile_instructions, str) and profile_instructions.strip() else agent["instructions"]
    return (
        f"Твоя роль в EIDRUM: {agent['name']}. Специализация: {agent['purpose']}. "
        f"{instructions} Работай только доступными инструментами и соблюдай общие ограничения безопасности."
    )
