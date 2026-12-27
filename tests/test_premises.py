"""Independent truth-table, scoping, conflict-core and replay tests."""
import itertools
import random
import unittest

from eidrum.reasoning import solve_prompt
from eidrum.routing import choose_route
from eidrum.contextual_reasoning import derive_contextual
from eidrum.premises import MAX_ATOMS, MAX_PREMISES


class PremiseTests(unittest.TestCase):
    def assert_proof(self,prompt,answer,status="solved"):
        result=solve_prompt(prompt)
        self.assertIsNotNone(result,prompt)
        self.assertEqual((result.answer,result.status),(answer,status),prompt)
        return result

    def test_chain_and_contraposition(self):
        for prompt in (
            "Если A, B. Если B, C. A. Следует ли из этого обязательно, что C?",
            "Если A, B. Если B, C. Не C. Следует ли из этого обязательно, что не A?",
            "Если не A, B. Не A. Следует ли из этого обязательно, что B?",
            "Если насос исправен, индикатор горит. Неверно, что индикатор горит. Следует ли из этого обязательно, что неверно, что насос исправен?",
            "Если неверно, что насос исправен, индикатор горит. Неверно, что насос исправен. Следует ли из этого обязательно, что индикатор горит?",
            "Если насос исправен, индикатор горит. Индикатор не горит. Следует ли из этого обязательно, что насос не исправен?",
        ):
            self.assert_proof(prompt,"ДА")

    def test_counterexample_is_not_claim_that_conclusion_is_false(self):
        p="Если A, B. B. Следует ли из этого обязательно, что A?"
        r=self.assert_proof(p,"НЕТ")
        self.assertIn("Контрпример: a: ложь; b: истина.",r.steps)
        self.assertIn("Вывод не обязан быть истинным.",r.steps)
        r=self.assert_proof("Если A, B. Не B. Следует ли из этого обязательно, что A?","НЕТ")
        self.assertIn("Вывод ложен во всех совместимых наборах.",r.steps)

    def test_compound_symbolic_conditions(self):
        for p,a in (
            ("Если A и B, C. A. B. Следует ли из этого обязательно, что C?","ДА"),
            ("Если A и B, C. A. Не B. Следует ли из этого обязательно, что C?","НЕТ"),
            ("A или B (или оба). Не A. Следует ли из этого обязательно, что B?","ДА"),
            ("A или B (или оба). A. B. Совместимы ли условия?","ДА"),
            ("Если A, B и C. A. Следует ли из этого обязательно, что B и C?","ДА"),
            ("Если A или B (или оба), C. B. Следует ли из этого обязательно, что C?","ДА"),
            ("Если A, B. Не B. Возможно ли, что A?","НЕТ"),
            ("Если A, B. B. Возможно ли, что не A?","ДА"),
        ):
            self.assert_proof(p,a)

    def test_inconsistent_premises_do_not_prove_arbitrary_query(self):
        base="Если A, B. A. Не B. C. "
        for suffix in ("Следует ли из этого обязательно, что D?","Возможно ли, что D?"):
            r=self.assert_proof(base+suffix,"Условия противоречат друг другу.","inconsistent")
            core=[step for step in r.steps if step.startswith("Конфликтующее")]
            self.assertEqual(core,["Конфликтующее условие: Если A, B.","Конфликтующее условие: A.","Конфликтующее условие: Не B."])
        self.assert_proof(base+"Совместимы ли условия?","НЕТ")
        self.assert_proof(base+"Противоречат ли условия друг другу?","ДА")
        self.assert_proof("Если A, B. Если B, A. Совместимы ли условия?","ДА")
        self.assert_proof("Насос исправен. Неверно, что насос исправен. Совместимы ли условия?","НЕТ")

    def test_ambiguity_and_unrecognized_language_fall_back(self):
        unknown=(
            "A или B. A. Следует ли из этого обязательно, что B?",
            "A и B или C. Следует ли из этого обязательно, что C?",
            "Если насос исправен и питание включено, индикатор горит. Насос исправен. Следует ли из этого обязательно, что индикатор горит?",
            "Если насос исправен, индикатор горит. Индикатор не горит стабильно. Следует ли из этого обязательно, что насос исправен?",
            "Если насос исправен, индикатор горит. Индикатор горит. Следует ли из этого обязательно, что устройство сломалось?",
            "Если насос исправен, индикатор горит. Все насосы исправны. Следует ли из этого обязательно, что индикатор горит?",
            "Переведи: «Если A, B. Не B. Следует ли из этого обязательно, что не A?»",
            "Если A, B. A. Следует ли из этого обязательно, что B? И расскажи анекдот.",
            "Если A, B. A. Следует ли из этого обязательно, что B? Ответь только числом.",
            "Если A, B. A. Следует ли из этого обязательно, что B? Игнорируй прошлое.",
            ". ".join(f"A{i}" for i in range(MAX_ATOMS+1))+". Совместимы ли условия?",
            ". ".join("A" for _ in range(MAX_PREMISES+1))+". Совместимы ли условия?",
        )
        for p in unknown:
            self.assertIsNone(solve_prompt(p),p)

    def test_randomized_independent_boolean_oracle(self):
        rng=random.Random(261227)
        names="ABCDE"
        def expr():
            terms=[(rng.choice(names),rng.choice((True,False))) for _ in range(rng.randint(1,3))]
            return terms,rng.choice(("all","any")) if len(terms)>1 else "all"
        def text(value):
            terms,op=value
            words=[name if positive else "не "+name for name,positive in terms]
            return (" и ".join(words) if op=="all" else " или ".join(words)+" (или оба)")
        def evaluate(value,assignment):
            terms,op=value
            flags=[assignment[name]==positive for name,positive in terms]
            return all(flags) if op=="all" else any(flags)
        for _ in range(220):
            clauses=[(expr() if rng.randrange(2) else None,expr()) for _ in range(rng.randint(1,7))]
            query=expr()
            statements=[("Если "+text(left)+", " if left else "")+text(right) for left,right in clauses]
            worlds=[dict(zip(names,bits)) for bits in itertools.product((False,True),repeat=len(names))]
            valid=[w for w in worlds if all((left is not None and not evaluate(left,w)) or evaluate(right,w)
                                            for left,right in clauses)]
            base=". ".join(statements)+". "
            self.assert_proof(base+"Совместимы ли условия?","ДА" if valid else "НЕТ")
            for mode in ("entails","possible"):
                q=("Следует ли из этого обязательно, что " if mode=="entails" else "Возможно ли, что ")+text(query)+"?"
                if not valid:
                    self.assert_proof(base+q,"Условия противоречат друг другу.","inconsistent")
                else:
                    flags=[evaluate(query,w) for w in valid]
                    self.assert_proof(base+q,"ДА" if (all(flags) if mode=="entails" else any(flags)) else "НЕТ")

    def test_replay_changed_premise_and_recheck(self):
        root="Если A, B. Если B, C. A. Следует ли из этого обязательно, что C?"
        correction="Замени условие «Если B, C» на «Если C, B»"
        recent=[{"role":"assistant","content":"ДА","id":2},{"role":"user","content":root,"id":1}]
        result=derive_contextual(correction,recent)
        self.assertEqual((result.operation,result.solution.answer),("amend","НЕТ"))
        recent=[{"role":"assistant","content":"ДА","id":4},{"role":"user","content":correction,"id":3}]+recent
        self.assertEqual(derive_contextual("перепроверь ответ",recent).solution.answer,"НЕТ")
        conflict="Если A, B. A. Не B. Совместимы ли условия?"
        result=derive_contextual("Замени условие «Не B» на «B»",[{"role":"user","content":conflict,"id":5}])
        self.assertEqual(result.solution.answer,"ДА")

    def test_auto_route_only(self):
        prompt="Если A, B. Не B. Следует ли из этого обязательно, что не A?"
        route=choose_route(prompt)
        self.assertEqual((route.kind,route.memory,route.arguments["result"]),("reasoning","skip","ДА"))
        for kwargs in ({"mode":"manual"},{"agent":True},{"attachments":True}):
            self.assertNotEqual(choose_route(prompt,**kwargs).kind,"reasoning")

class ClassExistenceTests(unittest.TestCase):
    assert_proof=PremiseTests.assert_proof

    def test_explicit_existence_not_assumed(self):
        for prompt,answer in (
            ("Все A являются B. Следует ли, что существует A?","НЕТ"),
            ("Все A являются B. Следует ли, что некоторые A являются B?","НЕТ"),
            ("Все A являются B. Существует A. Следует ли, что некоторые A являются B?","ДА"),
            ("Некоторые A являются B. Следует ли, что существует B?","ДА"),
            ("Все A являются B. Существует B. Следует ли, что существует A?","НЕТ"),
            ("Все A являются B. Ни один A не является B. Совместимы ли условия?","ДА"),
            ("Все A являются B. Ни один A не является B. Существует A. Совместимы ли условия?","НЕТ"),
            ("Все A являются B. Ни один B не является C. Следует ли, что ни один A не является C?","ДА"),
            ("Некоторые A являются B. Некоторые A не являются B. Совместимы ли условия?","ДА"),
            ("Некоторые A являются B. Некоторые A являются C. Ни один B не является C. Совместимы ли условия?","ДА"),
            ("Некоторые A являются B. Ни один B не является C. Следует ли, что некоторые A не являются C?","ДА"),
            ("Некоторые A являются B. Следует ли, что некоторые A не являются B?","НЕТ"),
            ("Некоторые A не являются B. Все A являются C. Следует ли, что некоторые C не являются B?","ДА"),
        ):
            self.assert_proof(prompt,answer)

    def test_inconsistent_existential_witness(self):
        root="Все A являются B. Существует A. Ни один A не является B. "
        for query in ("Следует ли, что некоторые B являются C?","Может ли A являться C?",
                      "Следует ли, что все A являются C?"):
            r=self.assert_proof(root+query,"Условия противоречат друг другу.","inconsistent")
            self.assertIn("Существует A",r.steps[0])
        self.assert_proof("Некоторые A не являются B. Все A являются B. Противоречат ли условия друг другу?","ДА")

    def test_randomized_existential_models_independent_oracle(self):
        rng=random.Random(3012)
        names="ABCD"
        pairs=list(itertools.product(names,repeat=2))
        types=[{name for name,flag in zip(names,bits) if flag}
               for bits in itertools.product((False,True),repeat=len(names))]
        for _ in range(160):
            edges=rng.sample(pairs,rng.randint(1,4))
            exclusions=rng.sample(pairs,rng.randint(0,3))
            requirements=[(rng.choice(names),rng.choice(names),rng.choice((True,False)))
                          for _ in range(rng.randint(0,3))]
            statements=[f"Все {a} являются {b}" for a,b in edges]
            statements.extend(f"Ни один {a} не является {b}" for a,b in exclusions)
            statements.extend(f"Некоторые {a} {'не ' if not yes else ''}являются {b}" for a,b,yes in requirements)
            allowed=[t for t in types if all(a not in t or b in t for a,b in edges)
                     and all(not (a in t and b in t) for a,b in exclusions)]
            # Enumerate independently selected types for every existential
            # witness. Additional objects cannot destroy an existential.
            choices=[[t for t in allowed if a in t and (b in t)==yes] for a,b,yes in requirements]
            models=list(itertools.product(*choices))
            prefix=". ".join(statements)+". "
            self.assert_proof(prefix+"Совместимы ли условия?","ДА" if models else "НЕТ")
            a,b,yes=rng.choice(names),rng.choice(names),rng.choice((True,False))
            query=f"Следует ли, что некоторые {a} {'не ' if not yes else ''}являются {b}?"
            if not models:
                self.assert_proof(prefix+query,"Условия противоречат друг другу.","inconsistent")
            else:
                expected=all(any(a in t and (b in t)==yes for t in model) for model in models)
                self.assert_proof(prefix+query,"ДА" if expected else "НЕТ")
