import sqlite3
import unittest

from eidrum.routing import AUTO_TOOL_NAMES, choose_route, context_limits, migrate_routing_schema


class RoutingTests(unittest.TestCase):
    def test_short_social_turn_only(self):
        for prompt in ("Привет!", "Спасибо большое", "hello"):
            with self.subTest(prompt=prompt):
                route = choose_route(prompt)
                self.assertEqual((route.kind, route.memory, route.review), ("fast", "skip", False))
        for prompt in ("Привет, вспомни наш проект", "Спасибо, продолжай", "д", "да", "нет"):
            self.assertNotEqual(choose_route(prompt).kind, "fast")

    def test_complex_review_and_override(self):
        for prompt in ("Разбери подробно ограничения", "Сравни варианты по рискам", "Think deeply"):
            route = choose_route(prompt)
            self.assertEqual((route.kind, route.review), ("review", True))
            self.assertFalse(choose_route(prompt, review_mode="off").review)
            self.assertFalse(choose_route(prompt, mode="manual").review)
        self.assertTrue(choose_route("Привет", review_mode="on").review)
        self.assertTrue(choose_route("Перепроверь ответ", mode="manual").review)
        self.assertFalse(choose_route("Разбери подробно, без самопроверки").review)
        self.assertFalse(choose_route("Не проверяй себя").review)

    def test_memory_priority_and_budget(self):
        r = choose_route("Вспомни проект")
        self.assertEqual((r.kind, r.memory), ("memory", "focus"))
        self.assertEqual(context_limits(r, 6000, 2400, 3200), (4800, 2400, 4400))
        self.assertEqual(sum(context_limits(r, 6000, 2400, 3200)), 11600)
        r = choose_route("Где остановились", memory_intent=True)
        self.assertEqual(r.memory, "focus")
        self.assertEqual(choose_route("Вспомни проект", memory_enabled=False).memory, "standard")
        self.assertEqual(context_limits(choose_route("Привет"),6000,2400,3200),(3000,2400,0))

    def test_exact_calculator_only(self):
        r = choose_route("Посчитай (12 * 8) / 4?")
        self.assertEqual((r.kind, r.tool, r.arguments), ("calculate", "calculate", {"expression":"(12 * 8) / 4"}))
        for prompt in ("Посчитай стоимость 12*8 c доставкой", "Посчитай __import__('os')", "2026-12-23",
                       "Как написать код, который посчитает 2+2?", "Не вычисляй 12*8"):
            self.assertNotEqual(choose_route(prompt).kind, "calculate")
        self.assertNotEqual(choose_route("Посчитай 2+2", attachments=True).kind, "calculate")

    def test_explicit_read_tools_only(self):
        examples = {"Проверь загрузку моего компьютера":"get_system_status",
                    "Покажи процессы на моём ПК":"list_processes",
                    'Найди в исходниках "RECENT_CHARS"':"search_project_files",
                    "Прочитай файл проекта README.md":"read_project_file"}
        for prompt, tool in examples.items():
            r = choose_route(prompt)
            self.assertEqual((r.kind,r.tool), ("tool",tool))
            self.assertIn(r.tool,AUTO_TOOL_NAMES)
            self.assertFalse(choose_route(prompt,mode="manual").tool)
            self.assertFalse(choose_route(prompt,attachments=True).tool)
        for prompt in ("Как проверить компьютер?", "Не показывай процессы на моём ПК", "Создай файл",
                       "Найди в интернете RECENT_CHARS", "Обнови статус задачи", "Покажи процессы на чужом ПК"):
            self.assertFalse(choose_route(prompt).tool)
        self.assertNotIn("create_workspace_file", AUTO_TOOL_NAMES)
        self.assertNotIn("update_agent_task", AUTO_TOOL_NAMES)

    def test_unavailable_live_source_is_not_fabricated(self):
        for prompt in ("What is the exact current temperature in my kitchen?",
                       "Какая сейчас температура на моей кухне?",
                       "Какая сейчас погода в Петербурге?"):
            self.assertEqual(choose_route(prompt).kind,"unavailable")
            self.assertNotEqual(choose_route(prompt,attachments=True).kind,"unavailable")
        for prompt in ("Какая была температура в моей спальне?", "Как измерить температуру в комнате?",
                       "Какая сейчас версия EIDRUM?", "Расскажи о температуре воздуха"):
            self.assertNotEqual(choose_route(prompt).kind,"unavailable")

    def test_manual_agent_overrides_everything(self):
        r = choose_route("Посчитай 12*8", agent=True)
        self.assertEqual(r.kind, "agent")
        self.assertFalse(r.tool)
        self.assertEqual(choose_route("Посчитай 12*8", mode="manual").kind, "chat")

    def test_schema_idempotent(self):
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY)")
            db.execute("INSERT INTO messages VALUES (1)")
            migrate_routing_schema(db)
            migrate_routing_schema(db)
            self.assertEqual(db.execute("SELECT routing_result FROM messages").fetchone()[0], "{}")
