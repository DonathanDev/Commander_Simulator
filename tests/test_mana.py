import unittest
from itertools import product
import random
from commander_simulator.mana import ManaCost, ManaSource, mana, plan_payment

class ManaTests(unittest.TestCase):
    def test_cost_and_reduction(self):
        cost = ManaCost.parse("{2}{W}{B}{G}")
        self.assertEqual(cost.total, 5)
        self.assertEqual(cost.reduce_generic(9), ManaCost(0, mana("W", "B", "G")))
        self.assertEqual(cost.add_generic(4).total, 9)

    def test_invalid_symbols(self):
        for cost in ("{X}{G}", "{W/W}", "{C/U}", "{2/W}", "{S}", "{B/P}", "", "{-1}"):
            with self.subTest(cost=cost), self.assertRaises(ValueError):
                ManaCost.parse(cost)

    def test_five_green_not_abzan(self):
        sources = tuple(ManaSource(str(i), (mana("G"),)) for i in range(5))
        self.assertIsNone(plan_payment(ManaCost.parse("{2}{W}{B}{G}"), sources))

    def test_legal_five(self):
        sources = tuple(ManaSource(str(i), (mana(c),)) for i,c in enumerate("WBGCC"))
        p = plan_payment(ManaCost.parse("{2}{W}{B}{G}"), sources)
        self.assertEqual(len(p.activations), 5)
        self.assertEqual(sum(p.spent), 5)

    def test_dual_cannot_pay_two_pips(self):
        dual = ManaSource("dual", (mana("W"), mana("G")))
        self.assertIsNone(plan_payment(ManaCost.parse("{W}{G}"), (dual,)))
        forest = ManaSource("forest", (mana("G"),))
        p = plan_payment(ManaCost.parse("{W}{G}"), (forest, dual))
        self.assertEqual({a.source_id: a.output for a in p.activations},
                         {"dual": mana("W"), "forest": mana("G")})

    def test_tapped_and_summoning_sickness(self):
        tapped = ManaSource("tapped", (mana("W"),), tapped=True)
        sick = ManaSource("creature", (mana("W"),), creature=True, summoning_sick=True)
        hasty = ManaSource("haste", (mana("W"),), creature=True, summoning_sick=True, haste=True)
        cost = ManaCost.parse("{W}")
        self.assertIsNone(plan_payment(cost, (tapped, sick)))
        self.assertEqual(plan_payment(cost, (tapped, sick, hasty)).activations[0].source_id, "haste")

    def test_multi_output_and_pool(self):
        big = ManaSource("big", (mana("C", "C"),))
        p = plan_payment(ManaCost.parse("{2}{W}"), (big,), mana("W"))
        self.assertEqual(len(p.activations), 1)
        self.assertEqual(sum(p.remaining), 0)
        p = plan_payment(ManaCost.parse("{1}"), (big,))
        self.assertEqual(p.remaining, mana("C"))

    def test_colorless_requirement(self):
        self.assertIsNone(plan_payment(ManaCost.parse("{C}"), (), mana("G")))
        self.assertIsNotNone(plan_payment(ManaCost.parse("{C}"), (), mana("C")))

    def test_flexible_source_preserved(self):
        dual = ManaSource("a-dual", (mana("W"), mana("G")))
        basic = ManaSource("z-basic", (mana("G"),))
        p = plan_payment(ManaCost.parse("{G}"), (dual, basic))
        self.assertEqual(p.activations[0].source_id, "z-basic")

    def test_duplicate_source_ids(self):
        source = ManaSource("same", (mana("G"),))
        with self.assertRaises(ValueError):
            plan_payment(ManaCost.parse("{G}"), (source, source))

    def test_against_exhaustive_small_cases(self):
        rng = random.Random(128)
        for _ in range(250):
            sources = tuple(ManaSource(str(i), tuple(
                tuple(mana(*rng.choices("WUBRGC", k=rng.randint(1, 3))))
                for _ in range(rng.randint(1, 3))), tapped=rng.random() < .2)
                for i in range(rng.randint(0, 5)))
            pool = mana(*rng.choices("WUBRGC", k=rng.randint(0, 2)))
            cost = ManaCost(rng.randint(0, 4), mana(*rng.choices("WUBRGC", k=rng.randint(0, 3))))
            choices = [(None, *s.options) for s in sources if s.available]
            expected = []
            for outputs in product(*choices):
                generated = tuple(pool[i] + sum(o[i] for o in outputs if o is not None)
                                  for i in range(6))
                if sum(generated) >= cost.total and all(
                        n >= r for n, r in zip(generated, cost.required)):
                    expected.append(sum(o is not None for o in outputs))
            plan = plan_payment(cost, sources, pool)
            self.assertEqual(plan is not None, bool(expected))
            if plan:
                self.assertEqual(len(plan.activations), min(expected))
                self.assertEqual(sum(plan.spent), cost.total)
                self.assertTrue(all(s >= r for s, r in zip(plan.spent, cost.required)))
                self.assertEqual(tuple(a + b for a, b in zip(plan.spent, plan.remaining)),
                                 tuple(pool[i] + sum(a.output[i] for a in plan.activations)
                                       for i in range(6)))

    def test_determinism(self):
        sources = tuple(ManaSource(str(i), (mana("W"), mana("G"))) for i in range(3))
        cost = ManaCost.parse("{1}{W}{G}")
        self.assertEqual(plan_payment(cost, sources), plan_payment(cost, tuple(reversed(sources))))

if __name__ == "__main__":
    unittest.main()
