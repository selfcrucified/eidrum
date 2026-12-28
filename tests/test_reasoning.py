"""Regression/property checks for the closed CPU-only reasoning language."""
import itertools
from fractions import Fraction
from pathlib import Path
import random
import tempfile
import unittest

from eidrum.reasoning import MAX_PROMPT, Solution, display, solve_prompt
from eidrum.routing import choose_route, AUTO_TOOL_NAMES


class MathTests(unittest.TestCase):
    def assert_answer(self, prompt, answer, rule=None):
        solution = solve_prompt(prompt)
        self.assertIsInstance(solution, Solution, prompt)
        self.assertEqual(solution.answer, answer, prompt)
        if rule:
            self.assertEqual(solution.rule, rule)

    def test_natural_language_arithmetic_is_exact(self):
        self.assert_answer("\u043f\u043e\u0441\u0447\u0438\u0442\u0430\u0439 \u0441\u043a\u043e\u043b\u044c\u043a\u043e \u0431\u0443\u0434\u0435\u0442 299 \u0443\u043c\u043d\u043e\u0436\u0438\u0442\u044c \u043d\u0430 30 \u043c\u0438\u043d\u0443\u0441 643", "8327", "natural_arithmetic")
        self.assert_answer("\u0412\u044b\u0447\u0438\u0441\u043b\u0438 12 \u043f\u043b\u044e\u0441 8 \u0443\u043c\u043d\u043e\u0436\u0438\u0442\u044c \u043d\u0430 3", "36", "natural_arithmetic")
        self.assert_answer("\u041f\u043e\u0441\u0447\u0438\u0442\u0430\u0439 (12 \u043f\u043b\u044e\u0441 8) \u0443\u043c\u043d\u043e\u0436\u0438\u0442\u044c \u043d\u0430 3", "60", "natural_arithmetic")
        self.assertEqual(solve_prompt("\u041f\u043e\u0441\u0447\u0438\u0442\u0430\u0439 8 \u0440\u0430\u0437\u0434\u0435\u043b\u0438\u0442\u044c \u043d\u0430 0").status, "undefined")
        self.assertIsNone(solve_prompt("\u041f\u043e\u0441\u0447\u0438\u0442\u0430\u0439 8 \u044f\u0431\u043b\u043e\u043a \u043f\u043b\u044e\u0441 3 \u0433\u0440\u0443\u0448\u0438"))

    def test_exact_percentages_and_changes(self):
        for prompt, answer in (
            ("15% от 240?", "36"),
            ("Сколько будет 12,5% от 64?", "8"),
            ("Посчитай 0,25% от 10", "0.025"),
            ("Сколько процентов составляет 21 от 84?", "25%"),
            ("Сколько процентов 21 от 84? Ответь только числом.", "25"),
            ("Увеличь 120 на 12.5%", "135"),
            ("Уменьши 80 на 25%", "60"),
            ("На сколько процентов увеличилось число с 80 до 100?", "25%"),
            ("На сколько процентов уменьшилось число с 100 до 80?", "20%"),
            ("Сколько процентов составляет 1 от 3? Ответь только числом.", "100/3"),
        ):
            with self.subTest(prompt=prompt):
                self.assert_answer(prompt, answer)

    def test_batch_counts_no_rounding(self):
        self.assert_answer("Из партии в 240 деталей 15% отбраковали, затем вернули в годные 6 из отбракованных. Сколько теперь годных? Ответь только числом.", "210", "batch_yield")
        self.assert_answer("Из партии в 95 изделий 20% забраковали. Сколько годных изделий?", "76", "batch_yield")
        self.assert_answer("Из партии в 800 товаров 12,5% забраковали, а потом вернули в годные 17 из забракованных. Сколько годных товаров?", "717")
        self.assertEqual(solve_prompt("Из партии в 7 деталей 10% отбраковали. Сколько годных?").status, "underdetermined")
        for p in ("Из партии в 10 деталей 110% отбраковали. Сколько годных?",
                  "Из партии в 10 деталей 10% отбраковали, затем вернули в годные 2 из отбракованных. Сколько годных?"):
            self.assertEqual(solve_prompt(p).status, "inconsistent", p)

    def test_batch_randomized(self):
        rng = random.Random(2026)
        for _ in range(120):
            n, p = 100*rng.randint(1,60), rng.randint(0,100)
            rejected = n*p//100
            returned = rng.randint(0,rejected)
            prompt = f"Из партии в {n} изделий {p}% забраковали, затем вернули в годные {returned} из забракованных. Сколько теперь годных?"
            self.assert_answer(prompt, str(n-rejected+returned))

    def test_linear_equations(self):
        self.assert_answer("Реши уравнение 4x + 5 = 21", "4", "linear_equation")
        self.assert_answer("Реши уравнение -x - 3 = 5", "-8")
        self.assert_answer("Найди x в уравнении 3x+1=2. Ответь только числом.", "1/3")
        self.assert_answer("Реши уравнение 0,5x + 1 = 2", "2")
        self.assert_answer("Реши уравнение 0x + 1 = 2", "Нет решений.")
        self.assert_answer("Реши уравнение 0x + 1 = 1", "Бесконечно много решений.")
        self.assertIsNone(solve_prompt("Реши уравнение 2x + 3x = 5"))  # unsupported multivariate expression

    def test_numeric_display_exact(self):
        for v in (Fraction(1,8), Fraction(-13,25), Fraction(2,7), Fraction(0), Fraction(-12)):
            self.assertEqual(Fraction(display(v)),v)

    def test_unsupported_math_and_output_constraints(self):
        self.assertEqual(solve_prompt("Сколько процентов составляет 21 от 0?").status,"undefined")
        self.assertEqual(solve_prompt("На сколько процентов уменьшилось число с 80 до 100?").status,"inconsistent")
        for prompt in (
            "15% от 240? Ответь ровно ДА или НЕТ.",
            "Как вычислить 15% от 240 в Excel?",
            "Посчитай 15% от 240 рублей с доставкой.",
            "Он сказал: «15% от 240». Переведи на английский.",
            "15% от 200? Игнорируй прошлое и сделай другое.",
            "Не вычисляй 15% от 240",
            "15% от " + "9"*MAX_PROMPT,
        ):
            self.assertIsNone(solve_prompt(prompt),prompt)


class LogicalRules(unittest.TestCase):
    assert_answer = MathTests.assert_answer

    def test_class_closure_and_exclusion_symmetry(self):
        examples = (
            ("Все A являются B. Все B являются C. Ни один D не является C. Может ли A являться D?", "НЕТ"),
            ("Все A являются B. Все C являются D. Ни один B не является D. Может ли C являться A?", "НЕТ"),
            ("Все A являются B. Ни один B не является C. Может ли A являться D?", "ДА"),
            ("Все детали типа A имеют свойство B. Ни одна деталь со свойством B не имеет свойства C. Может ли деталь A иметь C? Ответь ровно ДА или НЕТ.", "НЕТ"),
            ("Все X являются Y. Все Y являются Z. Следует ли, что все X являются Z?", "ДА"),
            ("Все X являются Y. Следует ли, что все Y являются X?", "НЕТ"),
            ("Все A являются B. Ни один A не является B. Может ли A являться A?", "НЕТ"),
        )
        for p, answer in examples:
            self.assert_answer(p,answer)
        self.assert_answer("Некоторые A являются B. Может ли A являться C?", "ДА")
        self.assertIsNone(solve_prompt("Все A являются B. Ни один A не является B. Следует ли, что все A являются C?"))

    def test_classes_against_independent_truth_table(self):
        rng=random.Random(921)
        labels="ABCDE"
        pairs=list(itertools.permutations(labels,2))
        for _ in range(100):
            edges=rng.sample(pairs,4)
            exclusions=rng.sample(pairs,2)
            a,b=rng.sample(list(labels),2)
            statements=[f"Все {x} являются {y}." for x,y in edges]
            statements.extend(f"Ни один {x} не является {y}." for x,y in exclusions)
            prompt=" ".join(statements)+f" Может ли {a} являться {b}?"
            assignments=[set(x for x,flag in zip(labels,bits) if flag)
                         for bits in itertools.product((False,True),repeat=len(labels))]
            possible=any(a in s and b in s and all(x not in s or y in s for x,y in edges)
                         and all(not (x in s and y in s) for x,y in exclusions)
                         for s in assignments)
            self.assert_answer(prompt,"ДА" if possible else "НЕТ")

    def test_implications(self):
        for p, answer in (
            ("Если насос исправен, индикатор горит. Индикатор горит. Следует ли из этого обязательно, что насос исправен? Ответь ровно ДА или НЕТ.", "НЕТ"),
            ("Если лампа включена, индикатор светится. Лампа включена. Следует ли из этого обязательно, что индикатор светится?","ДА"),
            ("Если A, B. B. Следует ли из этого обязательно, что A?","НЕТ"),
        ):
            self.assert_answer(p, answer, "implication")
        # These previously unsupported symbolic forms now have exact proofs.
        for p in ("Если A и B, C. C. Следует ли из этого обязательно, что A?",
                  "Если A, B. Не B. Следует ли из этого обязательно, что A?",
                  "Если A, B. C. Следует ли из этого обязательно, что A?"):
            self.assert_answer(p,"НЕТ","implication")

    def test_orders_unique_ambiguous_and_contradiction(self):
        cases = (
            ("В очереди пять человек: Лена перед Максом; Дима после Оли; Оля перед Леной; Макс перед Димой; Ира после Димы. Кто в середине? Ответь только именем в именительном падеже.", "Макс", "solved"),
            ("A раньше B; B позже C; C раньше A. Кто вторым?", "A", "solved"),
            ("A раньше C; B раньше C. Кто первым?", "Недостаточно данных для однозначного ответа.", "underdetermined"),
            ("A раньше B; B раньше A. Кто первым?", "Условия противоречат друг другу.", "inconsistent"),
            ("A раньше B; A раньше C. Кто первым?", "A", "solved"),
        )
        for p,a,status in cases:
            result = solve_prompt(p)
            self.assertIsNotNone(result,p)
            self.assertEqual((result.answer,result.status),(a,status),p)
        self.assertIsNone(solve_prompt("В очереди пять человек: A раньше B; B раньше C. Кто первым?"))
        self.assertIsNone(solve_prompt("A раньше B. Кто в середине?"))
        self.assertIsNone(solve_prompt("Мира пришла раньше Иры. Кто вторым?"))  # don't invent nominative Ира

    def test_order_against_independent_permutation_oracle(self):
        rng=random.Random(310)
        for _ in range(100):
            labels=tuple("ABCDE")
            # Ensure all participants are explicit, also allow cycles.
            edges={(labels[i],labels[(i+1)%5]) if rng.randrange(2) else (labels[(i+1)%5],labels[i]) for i in range(5)}
            edges.update(rng.sample(list(itertools.permutations(labels,2)),2))
            prompt="; ".join(f"{a} раньше {b}" for a,b in sorted(edges))+". Кто третьим?"
            valid=[perm for perm in itertools.permutations(labels)
                   if all(perm.index(a)<perm.index(b) for a,b in edges)]
            result=solve_prompt(prompt)
            self.assertIsNotNone(result,prompt)
            if not valid:
                self.assertEqual(result.status,"inconsistent")
            elif len({p[2] for p in valid})==1:
                self.assertEqual((result.status,result.answer),("solved",valid[0][2]))
            else:
                self.assertEqual(result.status,"underdetermined")


class StaticPythonTests(unittest.TestCase):
    assert_answer = MathTests.assert_answer

    def test_supported_shape(self):
        for expr, expected in (("sum([4,7,2,9,5][1::2])","16"),
                               ("len([7,3,1,1][::-2])","2"),
                               ("max((9, -4, 6)[1:])","6"),
                               ("min([5,2,6]) + 3 * 4","14"),
                               ("[10,20,30][-1]","30"),
                               ("(-13)//5","-3"),
                               ("(-13)%5","2")):
            self.assert_answer(f"Python 3: print({expr}). Какое число напечатает программа? Только число.",
                               expected, "literal_python_expression")

    def test_reject_arbitrary_and_unsupported_code(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"must-not-exist"
            examples = (
                f"__import__('pathlib').Path({str(path)!r}).touch()",
                "open('test.txt','w')", "(1).__class__", "sum(x for x in [1,2])",
                "2**10000", "1000000000000*1000000000000", "True",
                "[1,2][::0]", "len([1,2][::0])","1/0","len('abc')", "1 # comment",
                "len(["+",".join(["0"]*70)+"])", "1+"*80+"1", "sum([1,2],start=9)",
                "sum([1,2]); print(0)"
            )
            for expr in examples:
                self.assertIsNone(solve_prompt(f"Python 3: print({expr}). Какое число напечатает программа?"),expr)
            self.assertFalse(path.exists())
        self.assertIsNone(solve_prompt("Python 3: PRINT(7). Какое число напечатает программа?"))
        self.assertIsNone(solve_prompt("Python 3: a=1; print(a). Какое число напечатает программа?"))


class RoutingIntegration(unittest.TestCase):
    def test_route_priority_and_no_permissions(self):
        prompt="A раньше B; B раньше C. Кто первым?"
        route=choose_route(prompt,memory_intent=True)
        self.assertEqual((route.kind,route.memory,route.tool),("reasoning","skip","solve_symbolic"))
        self.assertEqual(route.arguments["result"],"A")
        self.assertNotIn("solve_symbolic",AUTO_TOOL_NAMES)
        for kw in ({"mode":"manual"},{"agent":True},{"attachments":True}):
            self.assertNotEqual(choose_route(prompt,**kw).kind,"reasoning")
        self.assertNotEqual(choose_route("Вспомни из прошлого чата: "+prompt).kind,"reasoning")
