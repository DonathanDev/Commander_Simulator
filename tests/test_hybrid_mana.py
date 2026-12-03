"""Ordinary two-color hybrid pips are exact unit-cost alternatives."""
from itertools import product
import random
import unittest

from commander_simulator.cards import CardDefinition, Coverage
from commander_simulator.mana import ManaCost, ManaSource, mana, plan_payment


class HybridManaTests(unittest.TestCase):
    def test_parse_reduce_and_add_keep_hybrid_cost_floor(self):
        cost = ManaCost.parse("{2}{G/W}{G/W}{G/W}")
        self.assertEqual(cost.hybrid, (("G", "W"),) * 3)
        self.assertEqual(cost.required, mana())
        self.assertEqual(cost.total, 5)
        reduced = cost.reduce_generic(9)
        self.assertEqual(reduced.generic, 0)
        self.assertEqual(reduced.total, 3)
        self.assertEqual(reduced.hybrid, cost.hybrid)
        self.assertEqual(reduced.add_generic(2), cost)
        self.assertIsNone(plan_payment(reduced, (), mana("G", "W")))

    def test_repeated_hybrid_paid_with_either_or_mixed(self):
        cost = ManaCost.parse("{2}{G/W}{G/W}{G/W}")
        for pips in ("WWWCC", "GGGCC", "WWGCC", "WGGCC"):
            with self.subTest(pips=pips):
                payment = plan_payment(cost, (), mana(*pips))
                self.assertIsNotNone(payment)
                self.assertEqual(payment.spent, mana(*pips))
                self.assertEqual(payment.remaining, mana())
        self.assertIsNone(plan_payment(cost, (), mana(*"GWBUC")))

    def test_overlapping_hybrid_options_not_greedily_stranded(self):
        cost = ManaCost.parse("{W/U}{U/B}")
        self.assertEqual(cost.requirement_options(),
                         tuple(sorted((mana("W", "U"), mana("W", "B"),
                                       mana("U", "U"), mana("U", "B")))))
        for pool in (mana("W", "U"), mana("U", "B"), mana("W", "B")):
            self.assertIsNotNone(plan_payment(cost, (), pool))
        self.assertIsNone(plan_payment(cost, (), mana("W", "W")))
        self.assertIsNone(plan_payment(cost, (), mana("B", "B")))

    def test_fixed_pips_before_hybrid_and_generic(self):
        cost = ManaCost.parse("{1}{W}{W/U}{C}")
        self.assertEqual(cost.required, mana("W", "C"))
        self.assertEqual(cost.color_needs, mana("W", "W", "U", "C"))
        self.assertIsNone(plan_payment(cost, (), mana("U", "U", "C", "C")))
        payment = plan_payment(cost, (), mana("W", "U", "G", "C"))
        self.assertEqual(payment.spent, mana("W", "U", "G", "C"))

    def test_sources_multi_output_and_single_activation(self):
        cost = ManaCost.parse("{G/W}{G/W}")
        dual = ManaSource("dual", (mana("G"), mana("W")))
        self.assertIsNone(plan_payment(cost, (dual,)))
        large = ManaSource("large", (mana("G", "W", "C"),))
        payment = plan_payment(cost, (dual, large))
        self.assertEqual(len(payment.activations), 1)
        self.assertEqual(payment.activations[0].source_id, "large")
        self.assertEqual(payment.spent, mana("G", "W"))
        self.assertEqual(payment.remaining, mana("C"))

    def test_determinism_and_flexible_source_preservation(self):
        cost = ManaCost.parse("{G/W}")
        flexible = ManaSource("a-dual", (mana("G"), mana("W")))
        basic = ManaSource("z-basic", (mana("W"),))
        sources = (flexible, basic)
        payment = plan_payment(cost, sources)
        self.assertEqual(payment.activations[0].source_id, "z-basic")
        self.assertEqual(payment, plan_payment(cost, tuple(reversed(sources))))

    def test_mana_value_is_printed_fixed_cost_not_reduced_cost(self):
        card = CardDefinition("hybrid", "Hybrid Fixture", "{2}{G/W}{G/W}{G/W}",
                              ("Enchantment",), ("G", "W"), (), "synthetic", Coverage.SUPPORTED)
        self.assertEqual(card.mana_value, 5)
        self.assertEqual(card.fixed_cost().reduce_generic(2).total, 3)
        land = CardDefinition("land", "Fixture Land", None, ("Land",), (), (),
                              "synthetic", Coverage.SUPPORTED)
        self.assertEqual(land.mana_value, 0)

    def test_invalid_hybrid_shapes_still_rejected(self):
        for text in ("{W/W}", "{2/W}", "{W/P}", "{W/U/P}", "{C/W}", "{W/S}", "{w/u}"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                ManaCost.parse(text)
        for pairs in ((("G", "G"),), (("C", "W"),), (("W", "U", "B"),), ("W/U",)):
            with self.subTest(pairs=pairs), self.assertRaises(ValueError):
                ManaCost(0, hybrid=pairs)

    def test_exhaustive_random_small_hybrid_costs(self):
        rng = random.Random(9871)
        for _ in range(200):
            fixed = mana(*rng.choices("WUBRGC", k=rng.randint(0, 2)))
            pairs = tuple(tuple(rng.sample("WUBRG", 2)) for _ in range(rng.randint(1, 4)))
            cost = ManaCost(rng.randint(0, 2), fixed, pairs)
            alternatives = {
                tuple(fixed[i] + symbols.count(c) for i, c in enumerate("WUBRGC"))
                for symbols in product(*pairs)
            }
            self.assertEqual(set(cost.requirement_options()), alternatives)
            pool = mana(*rng.choices("WUBRGC", k=rng.randint(0, 2)))
            sources = tuple(
                ManaSource(str(i), tuple(mana(*rng.choices("WUBRGC", k=rng.randint(1, 3)))
                                         for _ in range(rng.randint(1, 3))),
                           tapped=rng.random() < 0.2)
                for i in range(rng.randint(0, 5))
            )
            possible = []
            for outputs in product(*[(None, *s.options) for s in sources if s.available]):
                generated = tuple(pool[i] + sum(o[i] for o in outputs if o is not None)
                                  for i in range(6))
                if sum(generated) >= cost.total and any(
                    all(n >= r for n, r in zip(generated, req)) for req in alternatives
                ):
                    possible.append(sum(o is not None for o in outputs))
            plan = plan_payment(cost, sources, pool)
            self.assertEqual(plan is not None, bool(possible))
            if plan:
                self.assertEqual(len(plan.activations), min(possible))
                self.assertEqual(sum(plan.spent), cost.total)
                self.assertTrue(any(all(n >= r for n, r in zip(plan.spent, req))
                                    for req in alternatives))
                self.assertEqual(
                    tuple(a + b for a, b in zip(plan.spent, plan.remaining)),
                    tuple(pool[i] + sum(a.output[i] for a in plan.activations)
                          for i in range(6)),
                )


if __name__ == "__main__":
    unittest.main()
