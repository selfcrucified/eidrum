import unittest
from eidrum.dialogue import choose_focus, dialogue_system, disputed_context, strip_model_echo, LeadingEchoFilter, quoted_dialogue, resolve_intent, focused_history, choice_context
from eidrum.routing import Route
from eidrum.storage import DEFAULT_PERSONA

RECENT = [
    {"role":"assistant","content":"[E1] (старый ответ ИИ) [E2] (слова пользователя) Sydney is the capital."},
    {"role":"user","content":"Столица Австралии?"},
    {"role":"assistant","content":"Unrelated prior answer"},
    {"role":"user","content":"Не относящийся к вопросу запрос"},
]

class DialogueTests(unittest.TestCase):
    def test_focus_and_exclusions(self):
        for prompt, expected in (("кто убил кенеди","fact"),("Какая столица Канады? Только название.","fact"),("Назови ближайшую к Солнцу планету. Только название.","fact"),("Какой химический символ кислорода? Только символ.","fact"),("Нет, предыдущий ответ неверный. Исправь его и верни только правильный ответ.","correction"),("кто написал роман 1984","fact"),
                ("какой нахуй линкольн","correction"),("Какая нахуй Одесса? Назови правильную столицу.","correction"),("какое кино? при чем здесь кино","correction"),
                ("пиздец ты что несешь","correction"),("блять","reaction"),("да",""),("нет",""),("анекдот","creative"),
                ("кто убил моего кота",""),("кто написал это",""),("напомни что мы обсуждали","")):
            self.assertEqual(choose_focus(prompt,RECENT,route=Route()),expected,prompt)
        for kwargs in ({"project_id":"p"},{"attachments":True},{"route_mode":"manual"}):
            self.assertEqual(choose_focus("кто убил кенеди",RECENT,route=Route(),**kwargs),"")
        self.assertEqual(choose_focus("кто убил кенеди",RECENT,route=Route("memory")),"")
        self.assertEqual(choose_focus("пиздец ты что несешь",[],route=Route()),"")

    def test_connection_checks_are_social_reactions(self):
        prompts = (
            "\u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0430",
            "\u0430\u0443",
            "\u0442\u044b \u0442\u0443\u0442?",
            "\u0435\u0441\u0442\u044c \u0441\u0432\u044f\u0437\u044c?",
        )
        for prompt in prompts:
            with self.subTest(prompt=prompt):
                self.assertEqual(choose_focus(prompt, [], route=Route()), "reaction")

    def test_roast_requests_use_creative_focus(self):
        prompts = (
            "\u043f\u0440\u043e\u0436\u0430\u0440\u044c \u043c\u0435\u043d\u044f \u043a\u043e\u0440\u043e\u0442\u043a\u043e \u0438 \u0437\u043b\u043e",
            "\u043f\u043e\u0434\u043a\u043e\u043b\u0438 \u043c\u0435\u043d\u044f",
            "roast me",
        )
        for prompt in prompts:
            with self.subTest(prompt=prompt):
                self.assertEqual(choose_focus(prompt, [], route=Route()), "creative")

    def test_echo_stripped_from_inference_only_and_disputed_context(self):
        self.assertEqual(strip_model_echo(RECENT[0]["content"]),"Sydney is the capital.")
        text=disputed_context(RECENT)
        self.assertIn("Столица Австралии?",text)
        self.assertIn("Оспоренный ответ ИИ: Sydney is the capital.",text)
        self.assertNotIn("[E1]",text)
        self.assertIn("[E1]",RECENT[0]["content"])
        self.assertNotIn("Unrelated prior answer",text)

    def test_core_overrides_style_but_keeps_custom_profile(self):
        factual=dialogue_system("EIDRUM",DEFAULT_PERSONA,"fact")
        social=dialogue_system("EIDRUM",DEFAULT_PERSONA,"reaction")
        self.assertIn("без шуток",factual)
        self.assertNotIn("подколы",factual)
        self.assertIn("EIDRUM",social)
        self.assertNotIn("Шунт",social)
        self.assertIn("Мои инструкции",dialogue_system("НПС","Мои инструкции","fact"))


    def test_short_turns_are_bound_to_actual_offer_or_context(self):
        offer=[{"role":"assistant","content":"Хочешь, я выведу перевод?"},{"role":"user","content":"Переведи red."}]
        choice=[{"role":"assistant","content":"Красный или синий? Какой выбираешь?"}]
        joke=[{"role":"assistant","content":"Старый анекдот."},{"role":"user","content":"Расскажи анекдот."}]
        for prompt,recent,expected in (("д",offer,"ack"),("дв",offer,"ack"),("да",choice,"clarify"),
                  ("д",[],"clarify"),("да",RECENT,""),("а пса?",RECENT,"followup"),
                  ("короче",RECENT,"followup"),("ещё",joke,"creative_repeat"),("ещё анекдот",[],"creative"),
                  ("не смешно",joke,"reaction"),("а кто написал 1984?",RECENT,"fact")):
            self.assertEqual(choose_focus(prompt,recent,route=Route()),expected,prompt)
        self.assertEqual(choose_focus("продолжай",offer,route=Route("memory")),"")
        self.assertEqual(choose_focus("д",offer,route=Route(),project_id="project"),"")
        self.assertEqual(choose_focus("д",offer,route=Route(),attachments=True),"")
        self.assertEqual(choose_focus("д",offer,route=Route(),route_mode="manual"),"")

    def test_leading_echo_filter_checks_split_prefix_not_in_body_text(self):
        for parts,expected in ((["[","E10","] (старый ","ответ ИИ) ","Новый ответ."],"Новый ответ."),
             (["［E2］"," [E3] (слова пользователя)"," Привет"],"Привет"),
             (["[неизвестный ","источник] (старый ответ ИИ) ","Ответ"],"Ответ"),
             (["Нормальный ","текст [E1]"],"Нормальный текст [E1]"),
             (["[обычная ссылка]"," текст"],"[обычная ссылка] текст"),
             (["  Обычная строка"],"  Обычная строка")):
            f=LeadingEchoFilter()
            self.assertEqual("".join(f.feed(x) for x in parts)+f.finish(),expected)
        self.assertIn("Sydney",quoted_dialogue(RECENT,"reaction"))
        self.assertNotIn("[E1]",quoted_dialogue(RECENT,"reaction"))

    def test_choice_number_label_and_invalid_selection(self):
        rows=[{"id":2,"role":"assistant","content":"1. Бюджетная версия\n2. Мощная версия\nКакой вариант выбираешь?"},
              {"id":1,"role":"user","content":"Сравни для бюджета 5000."}]
        for prompt in ("второй","2","вариант 2","Мощная версия","выбираю второй вариант"):
            intent=resolve_intent(prompt,rows,route=Route())
            self.assertEqual((intent.focus,intent.selected),("selection",2),prompt)
            self.assertEqual(intent.metadata(rows)["anchor_message_id"],2)
            self.assertIn("2) Мощная версия — ВЫБРАН ПОЛЬЗОВАТЕЛЕМ",choice_context(intent))
        for prompt in ("да","д","вариант 9","0"):
            self.assertEqual(resolve_intent(prompt,rows,route=Route()).focus,"clarify")
        binary=[{"role":"assistant","content":"Красный или синий? Какой выбираешь?"}]
        self.assertEqual(resolve_intent("синий",binary,route=Route()).selected,2)
        self.assertEqual(resolve_intent("первый",binary,route=Route()).selected,1)

    def test_model_generated_clarification_is_not_trusted_as_bridge(self):
        previous=[{"id":2,"role":"assistant","content":"Красный или синий? Какой выбираешь?"},{"id":1,"role":"user","content":"Выбери цвет."}]
        bridge=[{"id":4,"role":"assistant","content":"Какой вариант выбираешь?","routing_result":{"deterministic_clarification":True,"dialogue_intent":{"option_count":2}}},
                {"id":3,"role":"user","content":"д"}]
        intent=resolve_intent("второй",bridge+previous,route=Route())
        self.assertEqual((intent.focus,intent.anchor,intent.selected),("selection",2,2))
        self.assertEqual(intent.metadata(bridge+previous)["anchor_message_id"],2)
        self.assertEqual([r["id"] for r in focused_history(bridge+previous,intent,1400)],[2,1])
        bridge[0].pop("routing_result")
        self.assertNotEqual(resolve_intent("второй",bridge+previous,route=Route()).focus,"selection")

    def test_multiple_clarifications_keep_exact_choice_source(self):
        rows=[{"id":8,"role":"assistant","content":"Какой вариант выбираешь?","routing_result":{"deterministic_clarification":True,"dialogue_intent":{"option_count":2}}},
              {"id":7,"role":"user","content":"да"},
              {"id":6,"role":"assistant","content":"Какой вариант выбираешь?","routing_result":{"deterministic_clarification":True,"dialogue_intent":{"option_count":2}}},
              {"id":5,"role":"user","content":"д"},
              {"id":4,"role":"assistant","content":"1) Коротко\n2) Подробно\nКакой вариант выбираешь?"},
              {"id":3,"role":"user","content":"Объясни план."}]
        intent=resolve_intent("2",rows,route=Route())
        self.assertEqual((intent.focus,intent.anchor,intent.selected),("selection",4,2))
        self.assertEqual(intent.metadata(rows)["anchor_message_id"],4)

    def test_number_without_choice_no_auto_selection(self):
        for text in ("1. Шаг 1\n2. Шаг 2\nЗадача выполнена.",
                     "```\n1. A\n2. B\nКакой вариант выбираешь?\n```",
                     "> 1. A\n> 2. B\n> Какой вариант выбираешь?",
                     "Красный или синий? Перейдём к другому вопросу."):
            self.assertNotEqual(choose_focus("2",[{"role":"assistant","content":text}],route=Route()),"selection",text)
        self.assertNotEqual(choose_focus("2",[],route=Route()),"selection")

    def test_ack_only_terminal_offer_and_explicit_decline(self):
        for text in ("Хочешь, сделаю сравнение?","**Следующий этап — настройка тестов.**"):
            rows=[{"role":"assistant","content":text}]
            self.assertEqual(choose_focus("д",rows,route=Route()),"ack")
            self.assertEqual(choose_focus("нет",rows,route=Route()),"decline")
        for text in ("Могу сравнить. Но уже не требуется.","Пример:\n> Могу сравнить?",
                     "```Могу сравнить?```","Красный или синий? Какой выбираешь?"):
            self.assertNotEqual(choose_focus("д",[{"role":"assistant","content":text}],route=Route()),"ack",text)
            self.assertNotEqual(choose_focus("нет",[{"role":"assistant","content":text}],route=Route()),"decline",text)

    def test_long_followup_keeps_task_and_relevant_passage_within_budget(self):
        rows=[{"id":4,"role":"assistant","content":"НАЧАЛО. "+("Наполнитель. "*300)+"Гарантию уточняем на три года. "+("Наполнитель. "*300)+"КОНЕЦ."},
              {"id":3,"role":"user","content":"Выбери устройство за 5000. "+("длинное описание "*300)+"Не предлагай облако."},
              {"id":2,"role":"assistant","content":"UNRELATED_STALE"},{"id":1,"role":"user","content":"Другая тема."}]
        intent=resolve_intent("а про гарантию?",rows,route=Route())
        self.assertEqual(intent.focus,"followup")
        local=focused_history(rows,intent,2400,("гарантию",))
        self.assertEqual([r["id"] for r in local],[4,3])
        self.assertIn("Гарантию уточняем",local[0]["content"])
        self.assertIn("за 5000",local[1]["content"])
        self.assertIn("Не предлагай облако",local[1]["content"])
        self.assertLessEqual(sum(len(r["content"])+20 for r in local),2400)
        self.assertGreater(len(rows[0]["content"]),5000)

    def test_followup_chain_keeps_original_constraint(self):
        rows=[{"id":6,"role":"assistant","content":"Текущий ответ. "*500},
              {"id":5,"role":"user","content":"подробнее"},
              {"id":4,"role":"assistant","content":"Предыдущий ответ."},
              {"id":3,"role":"user","content":"а по шуму?"},
              {"id":2,"role":"assistant","content":"Ответ."},
              {"id":1,"role":"user","content":"Сравни вентиляторы не дороже 5000."}]
        intent=resolve_intent("короче",rows,route=Route())
        local=focused_history(rows,intent,1800)
        self.assertIn(1,[r["id"] for r in local])
        self.assertIn(5,[r["id"] for r in local])
        self.assertIn("не дороже 5000",str(local))
        self.assertLessEqual(sum(len(r["content"])+20 for r in local),1800)

    def test_choice_respects_manual_project_attachment_and_new_user_scope(self):
        rows=[{"role":"assistant","content":"Красный или синий? Какой выбираешь?"}]
        for kwargs in ({"project_id":"p"},{"attachments":True},{"route_mode":"manual"}):
            self.assertEqual(choose_focus("второй",rows,route=Route(),**kwargs),"")
        self.assertEqual(choose_focus("второй",[{"role":"assistant","content":"Новая тема."}]+rows,route=Route()),"")
        self.assertEqual(choose_focus("второй",[dict(rows[0],attachments=[1])],route=Route()),"")


    def test_followup_after_named_selection_keeps_original_task(self):
        rows=[{"id":4,"role":"assistant","content":"Подходит.","routing_result":{"dialogue_focus":"selection"}},
              {"id":3,"role":"user","content":"Мощная версия"},
              {"id":2,"role":"assistant","content":"1. Мощная версия\n2. Тихая версия\nКакой вариант выбираешь?"},
              {"id":1,"role":"user","content":"Нужен компьютер без облака."}]
        intent=resolve_intent("подробнее",rows,route=Route())
        local=focused_history(rows,intent,1400)
        self.assertIn("без облака",str(local))
        self.assertIn("Мощная версия",str(local))

    def test_followup_skips_only_courtesy(self):
        rows=[{"id":4,"role":"assistant","content":"Пожалуйста!"},
              {"id":3,"role":"user","content":"спасибо"},
              {"id":2,"role":"assistant","content":"Гарантия три года."},
              {"id":1,"role":"user","content":"Сравни ноутбуки."}]
        intent=resolve_intent("подробнее",rows,route=Route())
        self.assertEqual(intent.anchor,2)
        local=focused_history(rows,intent,1400)
        self.assertEqual([r["id"] for r in local],[2,1])
        rows[0]["content"]="Новая важная информация."
        self.assertEqual(resolve_intent("подробнее",rows,route=Route()).anchor,0)
