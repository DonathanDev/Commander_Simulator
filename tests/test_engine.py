from collections import Counter
import unittest
from commander_simulator.demo import fixture
from commander_simulator.engine import Game, Action
from commander_simulator.game_state import Zone, Phase
from commander_simulator.pilot import DevelopmentPilot
from commander_simulator.cards import CardCatalog, CardDefinition, Coverage
from commander_simulator.deck import Deck

class EngineTests(unittest.TestCase):
    def setUp(self):
        self.deck, self.catalog, self.behaviors = fixture()

    def game(self, first=()):
        rest = list(self.deck.main)
        for name in first:
            rest.remove(name)
        return Game(self.deck, self.catalog, self.behaviors, 42,
                    fixed_order=tuple(first) + tuple(rest))

    def action(self, game, name):
        return next(a for a in game.legal_actions()
                    if game.state.definition(a.instance_id).name == name)

    def test_eight_turn_reproducible_and_conserved(self):
        a = Game(self.deck, self.catalog, self.behaviors, 42)
        result = a.run(DevelopmentPilot())
        b = Game(self.deck, self.catalog, self.behaviors, 42)
        self.assertEqual(result, b.run(DevelopmentPilot()))
        self.assertEqual(result["outcome"], "horizon")
        self.assertEqual(len(result["snapshots"]), 8)
        self.assertEqual(result["snapshots"][-1]["extra_draws"], 19)
        a.state.assert_invariants()
        self.assertEqual(len(a.state.cards), 100)
        self.assertEqual(sum(len(v) for v in result["final_zones"].values()), 100)
        self.assertEqual(sum(e["kind"] == "draw" and not e["extra"] for e in a.events), 8)
        self.assertEqual(sum(e["kind"] == "combat_skipped" for e in a.events), 8)
        self.assertTrue(all(x["hand_size"] <= 7 for x in result["snapshots"]))

    def test_legal_lands_and_sick_creature(self):
        g = self.game(("Workshop Grove", "Ivory Meadow", "Workshop Apprentice 0",
                       "Archivist 0", "Garden Ornament 0", "Field Notes 0", "Twilight Field"))
        g.state.turn = 1
        g.enter_phase(Phase.MAIN1)
        land = self.action(g, "Workshop Grove")
        g.execute(land)
        with self.assertRaises(ValueError):
            g.execute(land)
        self.assertFalse(any(a.kind == "land" for a in g.legal_actions()))
        g.execute(self.action(g, "Workshop Apprentice 0"))
        self.assertFalse(any(s.available for s in g.sources()))
        g.state.turn = 2
        g.state.lands_played = 0
        for p in g.state.permanents.values():
            p.tapped = False
        g.execute(self.action(g, "Ivory Meadow"))
        self.assertTrue(any(s.available and s.creature for s in g.sources()))
        g.execute(self.action(g, "Archivist 0"))
        self.assertEqual(g.state.extra_draws, 0)  # It was not in play at its own cast.
        g.state.assert_invariants()

    def test_cast_and_enter_triggers_distinct(self):
        g = self.game(("Workshop Grove", "Ivory Meadow", "Archivist 0", "Observatory 0",
                       "Garden Ornament 0", "Field Notes 0", "Workshop Apprentice 0"))
        g.state.turn = 3
        g.enter_phase(Phase.MAIN1)
        # Set a valid test battlefield without playing past turns.
        for name in ("Workshop Grove", "Ivory Meadow", "Archivist 0", "Observatory 0"):
            i = next(i for i in g.state.zones[Zone.HAND] if g.state.definition(i).name == name)
            g.state.move(i, Zone.HAND, Zone.BATTLEFIELD)
        g.execute(self.action(g, "Garden Ornament 0"))
        self.assertEqual(g.state.extra_draws, 2)
        self.assertEqual([e["event"] for e in g.events if e["kind"] == "trigger"], ["cast", "enter"])

    def test_tapped_land_unavailable(self):
        g = self.game(("Twilight Field", "Workshop Apprentice 0"))
        g.state.turn = 1
        g.enter_phase(Phase.MAIN1)
        g.execute(self.action(g, "Twilight Field"))
        self.assertFalse(g.sources()[0].available)
        self.assertFalse(any(a.kind == "cast" for a in g.legal_actions()))

    def test_commander_tax_and_origin(self):
        g = self.game(("Workshop Grove", "Workshop Grove", "Ivory Meadow", "Ivory Meadow"))
        g.state.turn = 4
        g.enter_phase(Phase.MAIN1)
        for i in tuple(g.state.zones[Zone.HAND][:4]):
            g.state.move(i, Zone.HAND, Zone.BATTLEFIELD)
        g.execute(self.action(g, "Expedition Captain"))
        self.assertEqual(g.state.commander_casts, 1)
        g.state.move(g.state.commander_id, Zone.BATTLEFIELD, Zone.COMMAND)
        for p in g.state.permanents.values():
            p.tapped = False
        self.assertFalse(any(a.instance_id == g.state.commander_id for a in g.legal_actions()))

    def test_illegal_phase_and_stale_payment(self):
        g = self.game(("Workshop Grove", "Workshop Apprentice 0"))
        self.assertEqual(g.legal_actions(), ())
        g.state.turn = 1
        g.enter_phase(Phase.MAIN1)
        g.execute(self.action(g, "Workshop Grove"))
        action = self.action(g, "Workshop Apprentice 0")
        next(iter(g.state.permanents.values())).tapped = True
        before = tuple(g.state.zones[Zone.HAND])
        with self.assertRaises(ValueError):
            g.execute(action)
        self.assertEqual(tuple(g.state.zones[Zone.HAND]), before)

    def test_draw_empty_stops(self):
        g = self.game()
        for i in tuple(g.state.zones[Zone.LIBRARY]):
            g.state.move(i, Zone.LIBRARY, Zone.GRAVEYARD)
        g.draw(extra=True)
        self.assertEqual(g.state.outcome, "deck_out")
        self.assertEqual(g.state.extra_draws, 0)
        g.draw(extra=True)
        self.assertEqual(sum(e["kind"] == "deck_out" for e in g.events), 1)

    def test_missing_behavior_rejected(self):
        behaviors = dict(self.behaviors)
        behaviors.pop(self.catalog.resolve("Workshop Grove").card_id)
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            Game(self.deck, self.catalog, behaviors, 42)

    def test_invalid_draw_order(self):
        with self.assertRaisesRegex(ValueError, "Fixed draw order"):
            Game(self.deck, self.catalog, self.behaviors, 42, fixed_order=())

    def test_action_cap(self):
        g = self.game(("Workshop Grove", "Workshop Apprentice 0"))
        r = g.run(DevelopmentPilot(), action_limit=1)
        self.assertEqual(r["outcome"], "action_cap")
        self.assertEqual(len(r["snapshots"]), 1)

    def test_phase_empties_pool(self):
        from commander_simulator.mana import mana, ZERO
        g = self.game()
        g.state.mana_pool = mana("G")
        g.enter_phase(Phase.MAIN2)
        self.assertEqual(g.state.mana_pool, ZERO)
        self.assertTrue(any(e["kind"] == "mana_emptied" for e in g.events))

if __name__ == "__main__":
    unittest.main()
