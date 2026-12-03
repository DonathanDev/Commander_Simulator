import unittest
from commander_simulator.mana import ManaCost, ManaSource, mana, plan_payment

class PaidManaTests(unittest.TestCase):
    def setUp(self):
        self.prairie = ManaSource("a-prairie", (mana("C"),),
                                  paid_options=(mana("G", "W"),))
        self.forest = ManaSource("z-forest", (mana("G"),))

    def test_no_self_funding(self):
        self.assertIsNone(plan_payment(ManaCost.parse("{G}{W}"), (self.prairie,)))

    def test_free_ability_available(self):
        p = plan_payment(ManaCost.parse("{C}"), (self.prairie,))
        self.assertEqual(p.activations[0].input_mana, mana())
        self.assertEqual(p.spent, mana("C"))

    def test_payment_order_and_accounting(self):
        p = plan_payment(ManaCost.parse("{G}{W}"), (self.prairie, self.forest))
        self.assertEqual([a.source_id for a in p.activations], ["z-forest", "a-prairie"])
        self.assertEqual(p.activations[1].input_mana, mana("G"))
        self.assertEqual(p.spent, mana("G", "W"))
        self.assertEqual(p.remaining, mana())

    def test_floating_mana(self):
        p = plan_payment(ManaCost.parse("{W}"), (self.prairie,), mana("B"))
        self.assertEqual(p.activations[0].input_mana, mana("B"))
        self.assertEqual(p.remaining, mana("G"))

    def test_two_paid_only_sources_cannot_bootstrap(self):
        sources = tuple(ManaSource(str(i), (), paid_options=(mana("G","W"),)) for i in range(2))
        self.assertIsNone(plan_payment(ManaCost.parse("{G}"), sources))

    def test_paid_chain_and_hybrid(self):
        sources = (self.prairie, ManaSource("b-filter", (), paid_options=(mana("W","W"),)))
        p = plan_payment(ManaCost.parse("{W}{W}{G/W}"), sources, mana("C"))
        self.assertEqual(len(p.activations), 2)
        self.assertEqual(p.remaining, mana())
        self.assertEqual(p, plan_payment(ManaCost.parse("{W}{W}{G/W}"), tuple(reversed(sources)), mana("C")))

    def test_unavailable_sources(self):
        for flags in ({"tapped":True}, {"creature":True,"summoning_sick":True}):
            source = ManaSource("filter", (), paid_options=(mana("G","W"),), **flags)
            self.assertIsNone(plan_payment(ManaCost.parse("{G}{W}"), (source,), mana("C")))

if __name__ == "__main__":
    unittest.main()
