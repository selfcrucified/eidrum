import unittest
from eidrum.dialogue import choose_focus, dialogue_system, disputed_context, strip_model_echo, LeadingEchoFilter, quoted_dialogue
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

    def test_echo_stripped_from_inference_only_and_disputed_context(self):
        self.assertEqual(strip_model_echo(RECENT[0]["content"]),"Sydney is the capital.")
        text=disputed_context(RECENT)
        self.assertIn("Столица Австралии?",text)
        self.assertIn("Оспоренный ответ ИИ: Sydney is the capital.",text)
        self.assertNotIn("[E1]",text)
        self.assertIn("[E1]",RECENT[0]["content"])
        self.assertNotIn("Unrelated prior answer",text)

    def test_core_overrides_style_but_keeps_custom_profile(self):
        factual=dialogue_system("Шунт",DEFAULT_PERSONA,"fact")
        social=dialogue_system("Шунт",DEFAULT_PERSONA,"reaction")
        self.assertIn("без шуток",factual)
        self.assertNotIn("подколы",factual)
        self.assertIn("подколы",social)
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
