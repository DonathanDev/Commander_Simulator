from dataclasses import replace
import unittest
from commander_simulator.demo import fixture
from commander_simulator.engine import Game, UnsupportedCardError
from commander_simulator.game_state import Zone, Phase
from commander_simulator.mana import mana
from commander_simulator.behaviors import Behavior

class PrimitiveTests(unittest.TestCase):
    def game(self, initial, changes):
        deck, catalog, behaviors = fixture()
        for name, kwargs in changes.items():
            i = catalog.resolve(name).card_id
            behaviors[i] = replace(behaviors[i], **kwargs)
        rest = list(deck.main)
        for name in initial:
            rest.remove(name)
        g = Game(deck, catalog, behaviors, 42, fixed_order=tuple(initial) + tuple(rest))
        g.state.turn = 2
        g.enter_phase(Phase.MAIN1)
        return g

    def put(self, g, name):
        i = next(i for i in g.state.zones[Zone.HAND] if g.state.definition(i).name == name)
        g.state.move(i, Zone.HAND, Zone.BATTLEFIELD)
        return i

    def test_count_mana_dynamic_includes_source(self):
        g = self.game(("Archivist 0", "Garden Ornament 0", "Garden Ornament 1"),
                      {"Archivist 0": {"mana_count_type": "Enchantment", "mana_count_colors": ("G", "W")}})
        source = self.put(g, "Archivist 0")
        self.put(g, "Garden Ornament 0")
        self.assertFalse(g.sources()[0].available)
        g.state.turn = 3
        self.assertEqual(g.sources()[0].options, (mana("G", "G"), mana("W", "W")))
        self.assertTrue(g.sources()[0].available)
        self.put(g, "Garden Ornament 1")
        self.assertEqual(g.sources()[0].options, (mana("G", "G", "G"), mana("W", "W", "W")))
        g.state.move(source, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        self.assertEqual(g.sources(), ())

    def test_generic_reducers_stack_preserve_colored_pips(self):
        g = self.game(("Archivist 0", "Archivist 1", "Ivory Meadow", "Garden Ornament 0", "Field Notes 0"),
                      {n: {"reduce_type": "Enchantment", "reduce_generic": 1}
                       for n in ("Archivist 0", "Archivist 1")})
        self.put(g, "Archivist 0")
        self.put(g, "Archivist 1")
        self.put(g, "Ivory Meadow")
        action = next(a for a in g.legal_actions() if g.state.definition(a.instance_id).name == "Garden Ornament 0")
        self.assertEqual(action.payment.spent, mana("W"))
        self.assertFalse(any(g.state.definition(a.instance_id).name == "Field Notes 0" for a in g.legal_actions()))

    def test_invalid_primitive(self):
        with self.assertRaises(ValueError):
            Behavior(mana_count_type="Enchantment")
        with self.assertRaises(ValueError):
            Behavior(reduce_type="Enchantment")

    def test_runtime_review_stops_trial_without_zone_changes(self):
        g = self.game(("Workshop Grove",), {})
        before = {z: list(ids) for z, ids in g.state.zones.items()}
        report = g.request_review((g.state.zones[Zone.HAND][0],), "Unimplemented interaction?")
        self.assertEqual(report["status"], "review_required")
        self.assertEqual(g.state.outcome, "review_required")
        self.assertEqual(g.legal_actions(), ())
        self.assertEqual(g.state.zones, before)
        self.assertEqual(g.events[-1]["kind"], "review_required")

    def test_structured_unsupported_error(self):
        deck, catalog, behaviors = fixture()
        for name in ("Archivist 0", "Workshop Grove"):
            behaviors.pop(catalog.resolve(name).card_id)
        with self.assertRaises(UnsupportedCardError) as cm:
            Game(deck, catalog, behaviors, 42)
        self.assertEqual(cm.exception.names, ("Archivist 0", "Workshop Grove"))
        self.assertEqual(cm.exception.review["status"], "review_required")
        self.assertEqual(cm.exception.review["cards"], [])

if __name__ == "__main__":
    unittest.main()
