import random
from time import perf_counter
import unittest
from commander_simulator.mana import ManaCost, ManaSource, mana, plan_payment

class PaidManaTests(unittest.TestCase):
    def setUp(self):
        self.dual_ability_filter = ManaSource("a-filter", (mana("C"),),
                                  paid_options=(mana("G", "W"),))
        self.forest = ManaSource("z-forest", (mana("G"),))

    def test_no_self_funding(self):
        self.assertIsNone(plan_payment(ManaCost.parse("{G}{W}"), (self.dual_ability_filter,)))

    def test_free_ability_available(self):
        p = plan_payment(ManaCost.parse("{C}"), (self.dual_ability_filter,))
        self.assertEqual(p.activations[0].input_mana, mana())
        self.assertEqual(p.spent, mana("C"))

    def test_payment_order_and_accounting(self):
        p = plan_payment(ManaCost.parse("{G}{W}"), (self.dual_ability_filter, self.forest))
        self.assertEqual([a.source_id for a in p.activations], ["z-forest", "a-filter"])
        self.assertEqual(p.activations[1].input_mana, mana("G"))
        self.assertEqual(p.spent, mana("G", "W"))
        self.assertEqual(p.remaining, mana())

    def test_floating_mana(self):
        p = plan_payment(ManaCost.parse("{W}"), (self.dual_ability_filter,), mana("B"))
        self.assertEqual(p.activations[0].input_mana, mana("B"))
        self.assertEqual(p.remaining, mana("G"))

    def test_two_paid_only_sources_cannot_bootstrap(self):
        sources = tuple(ManaSource(str(i), (), paid_options=(mana("G","W"),)) for i in range(2))
        self.assertIsNone(plan_payment(ManaCost.parse("{G}"), sources))

    def test_paid_chain_and_hybrid(self):
        sources = (self.dual_ability_filter, ManaSource("b-filter", (), paid_options=(mana("W","W"),)))
        p = plan_payment(ManaCost.parse("{W}{W}{G/W}"), sources, mana("C"))
        self.assertEqual(len(p.activations), 2)
        self.assertEqual(p.remaining, mana())
        self.assertEqual(p, plan_payment(ManaCost.parse("{W}{W}{G/W}"), tuple(reversed(sources)), mana("C")))

    def test_unavailable_sources(self):
        for flags in ({"tapped":True}, {"creature":True,"summoning_sick":True}):
            source = ManaSource("filter", (), paid_options=(mana("G","W"),), **flags)
            self.assertIsNone(plan_payment(ManaCost.parse("{G}{W}"), (source,), mana("C")))

    def test_paid_only_filter_and_zero_cost(self):
        source = ManaSource("paid-only", (), paid_options=(mana("G", "W"),))
        self.assertIsNone(plan_payment(ManaCost.parse("{C}"), (source,)))
        self.assertEqual(plan_payment(ManaCost.parse("{0}"), (source,)).activations, ())
        plan = plan_payment(ManaCost.parse("{G}{W}"), (source,), mana("B"))
        self.assertEqual(plan.activations[0].input_mana, mana("B"))

    def test_exhaustive_random_small_paid_costs(self):
        rng = random.Random(603)
        def add(a, b):
            return tuple(x + y for x, y in zip(a, b))
        def sub(a, b):
            return tuple(x - y for x, y in zip(a, b))
        def brute(values, unused, cost):
            if sum(values) >= cost.total and any(
                    all(v >= n for v, n in zip(values, req))
                    for req in cost.requirement_options()):
                return 0
            candidates = []
            for source in unused:
                rest = tuple(s for s in unused if s is not source)
                for output in source.options:
                    result = brute(add(values, output), rest, cost)
                    if result is not None:
                        candidates.append(result + 1)
                for color, amount in zip("WUBRGC", values):
                    if amount:
                        for output in source.paid_options:
                            result = brute(add(sub(values, mana(color)), output), rest, cost)
                            if result is not None:
                                candidates.append(result + 1)
            return min(candidates, default=None)

        for _ in range(240):
            def output():
                return mana(*rng.choices("WUBRGC", k=rng.randint(1, 3)))
            sources = []
            for i in range(rng.randint(1, 4)):
                free = tuple(output() for _ in range(rng.randint(0, 2)))
                paid = tuple(output() for _ in range(rng.randint(0, 2)))
                sources.append(ManaSource(str(i), free, paid_options=paid or (() if free else (output(),)),
                                          tapped=rng.random() < 0.15))
            sources = tuple(sources)
            pool = mana(*rng.choices("WUBRGC", k=rng.randint(0, 2)))
            cost = ManaCost(rng.randint(0, 3), mana(*rng.choices("WUBRGC", k=rng.randint(0, 2))),
                            (("W", "G"),) if rng.random() < 0.5 else ())
            expected = brute(pool, tuple(s for s in sources if s.available), cost)
            plan = plan_payment(cost, sources, pool)
            with self.subTest(cost=cost, sources=sources, pool=pool):
                self.assertEqual(None if plan is None else len(plan.activations), expected)
                self.assertEqual(plan, plan_payment(cost, tuple(reversed(sources)), pool))
                if plan is None:
                    continue
                values = pool
                used = set()
                for activation in plan.activations:
                    source = next(s for s in sources if s.source_id == activation.source_id)
                    self.assertTrue(source.available)
                    self.assertNotIn(source.source_id, used)
                    used.add(source.source_id)
                    self.assertTrue(all(v >= n for v, n in zip(values, activation.input_mana)))
                    self.assertIn(sum(activation.input_mana), (0, 1))
                    self.assertIn(activation.output, source.paid_options
                                  if sum(activation.input_mana) else source.options)
                    values = add(sub(values, activation.input_mana), activation.output)
                self.assertEqual(sum(plan.spent), cost.total)
                self.assertTrue(any(all(v >= n for v, n in zip(plan.spent, req))
                                    for req in cost.requirement_options()))
                self.assertEqual(values, add(plan.spent, plan.remaining))

    def test_wide_flexible_board(self):
        # Large surplus state space must not be enumerated for a small spell.
        sources = tuple(ManaSource(f"land-{i:02}", tuple(mana(c) for c in "WUBRG"))
                        for i in range(40)) + (
                            ManaSource("filter", (), paid_options=(mana("G", "W"),)),)
        started = perf_counter()
        plan = plan_payment(ManaCost.parse("{2}{G}{W}"), sources)
        self.assertEqual(len(plan.activations), 4)
        self.assertEqual(sum(plan.spent), 4)
        self.assertEqual(plan, plan_payment(ManaCost.parse("{2}{G}{W}"), tuple(reversed(sources))))
        self.assertIsNone(plan_payment(ManaCost.parse("{C}"), sources))
        print(f"\nPaid mana diagnostic: 3 plans, 41 sources, {perf_counter() - started:.6f}s")

if __name__ == "__main__":
    unittest.main()
