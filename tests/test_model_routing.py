import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from eidrum.model_routing import choose_model, get_settings, save_settings
from eidrum.routing import Route
from eidrum.storage import Store
from eidrum.server import create_backup_bytes, restore_backup_bytes

BASE = "base:8b"
FAST = "small:3b"
CODE = "coder:7b"
DEEP = "analyst:8b"
VISION = "vision-vl:3b"
MODELS = [BASE, FAST, CODE, DEEP, VISION]
ROLES = {"fast": FAST, "code": CODE, "deep": DEEP, "vision": VISION}


class ModelRoutingTests(unittest.TestCase):
    def choose(self, route=Route(), prompt="Обычный вопрос", **kwargs):
        installed = kwargs.pop("installed", MODELS)
        roles = kwargs.pop("roles", ROLES)
        return choose_model(BASE, installed, roles, route, prompt, policy="auto", **kwargs)

    def test_explicit_code_review_and_plan_dispatch(self):
        for prompt in ("Напиши скрипт на Python", "Review this JavaScript function", "Исправь программу на C++"):
            with self.subTest(prompt=prompt):
                choice = self.choose(prompt=prompt)
                self.assertEqual(choice.selected_model, CODE)
                self.assertEqual(choice.role, "code")
        self.assertEqual(self.choose(Route("review", review=True)).selected_model, DEEP)
        self.assertEqual(self.choose(Route("formalize")).selected_model, DEEP)
        for text in ("Напиши код доступа", "Проверь код ошибки", "Мне нравится Python", "Привет", "Как дела?"):
            self.assertEqual(self.choose(prompt=text).selected_model, BASE)
        self.assertEqual(self.choose(Route("memory", review=True), "Напиши скрипт из прошлого чата").selected_model, BASE)
        self.assertEqual(self.choose(Route("tool"), "Проверь исходный код").selected_model, BASE)

    def test_fast_never_displaces_warm_base_for_cold_specialist(self):
        route = Route("fast")
        for loaded, model, reason in (({BASE}, BASE, "base_already_loaded"), ({FAST}, FAST, "configured_specialist"),
                                     (set(), FAST, "configured_specialist"), (None, BASE, "residency_unknown")):
            with self.subTest(loaded=loaded):
                result = self.choose(route, loaded_models=lambda: loaded)
                self.assertEqual(result.selected_model, model)
                self.assertEqual(result.reason, reason)
        self.assertEqual(self.choose(route, loaded_models=Mock(side_effect=OSError())).selected_model, BASE)

    def test_pins_manual_missing_and_no_unconfigured_specialists(self):
        prompt = "Напиши скрипт на Python"
        self.assertEqual(self.choose(prompt=prompt, pinned=True).selected_model, BASE)
        self.assertEqual(self.choose(prompt=prompt, route_mode="manual").selected_model, BASE)
        self.assertEqual(self.choose(Route("agent"), prompt).selected_model, BASE)
        self.assertEqual(self.choose(prompt=prompt, roles={}).selected_model, BASE)
        self.assertEqual(self.choose(prompt=prompt, installed=[BASE]).reason, "specialist_unavailable")
        self.assertEqual(self.choose(prompt=prompt, roles={"code":VISION}).selected_model, BASE)
        self.assertEqual(choose_model(BASE, MODELS, ROLES, Route(), prompt).selected_model, BASE)

    def test_image_selection_does_not_change_base_and_requires_real_attachment(self):
        choice = self.choose(images=True, pinned=True)
        self.assertEqual(choice.selected_model, VISION)
        self.assertEqual(choice.base_model, BASE)
        self.assertEqual(self.choose(prompt="Нарисуй картинку").selected_model, BASE)
        self.assertEqual(self.choose(images=True, roles={}).reason, "only_vision")
        with self.assertRaises(ValueError):
            self.choose(images=True, roles={}, installed=[BASE, VISION, "other-vl"])
        with self.assertRaises(ValueError):
            self.choose(images=True, installed=[BASE])
        with self.assertRaises(ValueError):
            self.choose(Route("agent"), images=True)
        self.assertEqual(choose_model(VISION, MODELS, ROLES, Route(), "image", images=True).selected_model, VISION)

    def test_deterministic_never_queries_residency(self):
        never = Mock(side_effect=AssertionError("no model needed"))
        for kind in ("calculate", "reasoning", "unavailable"):
            self.assertIsNone(self.choose(Route(kind), loaded_models=never).selected_model)
        never.assert_not_called()

    def test_settings_validate_and_survive_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "data.sqlite")
            self.assertFalse(get_settings(store)["enabled"])
            saved = save_settings(store, {"enabled": True, "roles": ROLES}, MODELS)
            self.assertEqual(saved, {"enabled": True, "roles": ROLES})
            for bad in ({**ROLES,"code":"cloud:cloud"}, {**ROLES,"deep":VISION}, {**ROLES,"vision":BASE}):
                with self.assertRaises(ValueError):
                    save_settings(store, {"enabled": True,"roles":bad}, MODELS)
            self.assertEqual(get_settings(store), saved)
            backup = create_backup_bytes(store)
            # Missing tags may be kept but cannot be newly assigned while offline.
            save_settings(store,{"enabled":False,"roles":ROLES},[])
            self.assertFalse(get_settings(store)["enabled"])
            restore_backup_bytes(store, backup)
            self.assertEqual(get_settings(store), saved)
