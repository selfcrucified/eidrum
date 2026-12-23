"""Model-proposed arithmetic plans: exact literals, DAG validation, no tools."""
from fractions import Fraction
import json
import random
import unittest

from eidrum.formalization import (
    MAX_PLAN_CHARS, MAX_FRAMES, PlanError, candidate, source_numbers,
    execute_plan, model_plan, planner_messages, render_answer, plan_schema,
)
from eidrum.routing import choose_route, AUTO_TOOL_NAMES


PROMPT = "Сколько всего стоят 12 деталей по 75 рублей, если скидка 10%?"
PLAN = {"status":"solve","steps":[{"op":"mul","args":["N1","N2"]},
                                 {"op":"percent_decrease","args":["S1","N3"]}]}


class Fake:
    def __init__(self, chunks):
        self.chunks=chunks
        self.calls=[]
        self.closed=False

    def stream(self, model, messages, tools=None):
        self.calls.append((model,messages,tools))
        try:
            yield from self.chunks
        finally:
            self.closed=True


def frames(value):
    raw=json.dumps(value)
    return [{"message":{"content":raw[:13]},"done":False},
            {"message":{"content":raw[13:]},"done":True,"done_reason":"stop"}]


class FormalizationTests(unittest.TestCase):
    def assert_invalid(self, raw, code, prompt=PROMPT, sources=None):
        if not isinstance(raw,str):
            raw=json.dumps(raw)
        with self.assertRaises(PlanError) as cm:
            execute_plan(raw,prompt,source_numbers(prompt) if sources is None else sources)
        self.assertEqual(cm.exception.code,code)

    def test_exact_input_binding_and_answer(self):
        sources=candidate(PROMPT)
        self.assertEqual([x["value"] for x in sources],["12","75","10"])
        self.assertEqual([PROMPT[x["start"]:x["end"]] for x in sources],["12","75","10"])
        messages=planner_messages(PROMPT,sources)
        data=json.loads(messages[1]["content"])
        self.assertIn("⟦N2: 75⟧",data["task"])
        self.assertEqual([s["id"] for s in data["numbers"]],["N1","N2","N3"])
        result=execute_plan(json.dumps(PLAN),PROMPT,sources)
        self.assertEqual(result["result"],"810")
        self.assertEqual(result["steps"][0]["result"],"900")
        self.assertEqual(result["interpretation"],"model_proposed_not_independently_verified")
        self.assertIn("независимо не проверено",render_answer(PROMPT,result))
        self.assertEqual(render_answer(PROMPT+" Ответь только числом.",result),"810")

    def test_precise_source_numbers_never_split(self):
        p="Рассчитай разницу -2,5 и 1.25."
        self.assertEqual([s["value"] for s in candidate(p)],["-2.5","1.25"])
        for p in ("Посчитай 1 200 и 15", "Посчитай RTX3060 и 15", "Посчитай 2026-12-23 и 10",
                  "Сколько всего 1.2.3 и 4?", "Посчитай 1e5 и 3", "Рассчитай X-5 и 7",
                  "Рассчитай A+5 и 12", "Рассчитай 1,2345678 плюс 8",
                  "Посчитай 1234567890123 и 1", "Рассчитай 3 и 7 на 23.12.2026"):
            self.assertIsNone(candidate(p),p)

    def test_reject_unsupported_shape_and_routes(self):
        for prompt in ("Привет", "У меня 12 деталей и 75 рублей.", "Как настроить модель на 8 и 16 ГБ?",
                       "Вспомни расчёт 12 и 75", 'Переведи «Сколько всего 20 по 12?»',
                       "Сколько всего 12 по 75? Сколько 15 по 30?",
                       "Посчитай примерно 12 по 75", "Вычисли 12 по 75, округли результат.",
                       "Напиши код Python для расчёта 12 и 75",
                       "Как посчитать 12 по 75 в Excel?", "Сколько всего по предыдущим данным 12 и 75?"):
            self.assertIsNone(candidate(prompt),prompt)
        self.assertEqual(choose_route(PROMPT,mode="plan").kind,"formalize")
        self.assertNotEqual(choose_route(PROMPT).kind,"formalize")
        self.assertNotIn("calculate_plan",AUTO_TOOL_NAMES)
        for kw in ({"mode":"manual"},{"agent":True},{"attachments":True},{"memory_intent":True},{"review_mode":"on"}):
            self.assertNotEqual(choose_route(PROMPT,**{"mode":"plan",**kw}).kind,"formalize")
        self.assertEqual(choose_route("Посчитай 12*75").kind,"calculate")
        self.assertEqual(choose_route("15% от 240?").kind,"reasoning")
        self.assertEqual(choose_route("Привет!").kind,"fast")

    def test_invalid_schemas_refs_coverage_and_no_model_literals(self):
        def solve(*steps):
            return {"status":"solve","steps":list(steps)}
        self.assert_invalid('{"status":"solve","status":"unsupported"}',"invalid_json")
        self.assert_invalid('```json\n{}\n```',"invalid_json")
        self.assert_invalid({"status":"unsupported"},"unsupported")
        self.assert_invalid({"status":"unsupported","steps":[]},"unsupported")
        self.assert_invalid({"status":"solve","steps":PLAN["steps"],"answer":810},"schema")
        self.assert_invalid(solve({"op":"execute","args":["N1","N2","N3"]}),"schema")
        self.assert_invalid(solve({"op":"mul","args":["N1",75]}),"schema")
        self.assert_invalid(solve({"op":"mul","args":["N1","75"]}),"reference")
        self.assert_invalid(solve({"op":"mul","args":["N1","S2"]}),"reference")
        self.assert_invalid(solve({"op":"sum","args":["N1","N2","N99"]}),"reference")
        self.assert_invalid(solve({"op":"sum","args":["N1","N2"]}),"coverage")
        self.assert_invalid(solve({"op":"sum","args":["N1","N2","N3"]},{"op":"sum","args":["N1","N2","N3"]}),"coverage")
        self.assert_invalid(solve({"op":"div","args":["N1","N2","N3"]}),"schema")
        self.assert_invalid(solve({"op":[],"args":["N1","N2","N3"]}),"schema")
        self.assert_invalid(solve(*[{"op":"add","args":["N1","N2"]}]*13),"schema")
        altered=source_numbers(PROMPT)
        altered[0]["value"]="99"
        self.assert_invalid(PLAN,"reference",sources=altered)

    def test_exact_fractions_and_arithmetic_bounds(self):
        p="Рассчитай 1 и 3."
        r=execute_plan('{"status":"solve","steps":[{"op":"div","args":["N1","N2"]}]}',p,source_numbers(p))
        self.assertEqual(r["result"],"1/3")
        p="Рассчитай 90 и 0."
        self.assert_invalid({"status":"solve","steps":[{"op":"div","args":["N1","N2"]}]},"arithmetic",p)
        p="Рассчитай 999999999 и 999999999."
        self.assert_invalid({"status":"solve","steps":[{"op":"mul","args":["N1","N2"]}]},"range",p)
        p="Рассчитай процент выполнения: запланировано 160, сделано 128."
        r=execute_plan('{"status":"solve","steps":[{"op":"ratio_percent","args":["N2","N1"]}]}',p,source_numbers(p))
        self.assertEqual(r["result"],"80")
        self.assertIn("80%",render_answer(p,r))

    def test_randomized_discount_chain_against_fraction(self):
        rng=random.Random(38491)
        for _ in range(120):
            a,b,c=(rng.randint(2,100),rng.randint(2,100),rng.randint(0,100))
            p=f"Сколько всего стоят {a} товаров по {b} рублей, если скидка {c}%?"
            r=execute_plan(json.dumps(PLAN),p,source_numbers(p))
            self.assertEqual(Fraction(r["result"]),Fraction(a*b*(100-c),100))

    def test_schema_binding_and_structured_provider(self):
        class Structured(Fake):
            def stream_structured(self,model,messages,schema):
                self.schema=schema
                return self.stream(model,messages)
        model=Structured(frames(PLAN))
        result,_=model_plan(model,"mock:8b",PROMPT,candidate(PROMPT))
        self.assertEqual(result["result"],"810")
        self.assertEqual(model.schema,plan_schema(candidate(PROMPT)))
        ids=model.schema["properties"]["steps"]["items"]["properties"]["args"]["items"]["enum"]
        self.assertIn("N3",ids)
        self.assertNotIn("N4",ids)
        self.assertNotIn("75",ids)
        self.assertEqual(len(model.calls),1)

    def test_stream_and_budget(self):
        model=Fake(frames(PLAN))
        result,final=model_plan(model,"mock:8b",PROMPT,candidate(PROMPT))
        self.assertEqual(result["result"],"810")
        self.assertEqual(len(model.calls),1)
        self.assertIsNone(model.calls[0][2])
        self.assertTrue(model.closed)
        self.assertTrue(final["done"])
        for chunks,code in (
            ([{"message":{"content":"x"*(MAX_PLAN_CHARS+1)},"done":True}],"incomplete"),
            ([{"message":{"content":""},"done":False}]* (MAX_FRAMES+1),"incomplete"),
            ([{"message":{"content":json.dumps(PLAN)},"done":True,"done_reason":"length"}],"incomplete"),
            ([{"message":{"content":json.dumps(PLAN)},"done":False}],"incomplete"),
            ([{"message":{"tool_calls":[{"function":{"name":"run_shell"}}]},"done":True}],"schema"),
            (frames({"status":"unsupported"}),"unsupported"),
        ):
            model=Fake(chunks)
            with self.assertRaises(PlanError) as cm:
                model_plan(model,"mock:8b",PROMPT,candidate(PROMPT))
            self.assertEqual(cm.exception.code,code)
            self.assertTrue(model.closed)


if __name__=="__main__":
    unittest.main()
