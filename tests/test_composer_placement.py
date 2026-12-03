"""Synthetic placement tests; real-card certification needs the pinned DB."""
import unittest

from commander_simulator.behaviors import Behavior, TokenSpec, TriggerSpec
from commander_simulator.cards import CardCatalog, CardDefinition, Coverage
from commander_simulator.deck import Deck
from commander_simulator.engine import Game
from commander_simulator.game_state import Phase, Zone
from commander_simulator.pilot import DevelopmentPilot

ORNAMENT = TokenSpec("Test Ornament", ("Enchantment",))
PLACEMENT = Behavior(triggers=(TriggerSpec("enter", "composer_place", "Enchantment"),),
                     copyable=True)


class PlacementPilot(DevelopmentPilot):
    def __init__(self, name=None):
        self.desired = name
        self.choices = []

    def choose_composer_placement(self, game, source, candidates):
        names = tuple(game.state.definition(i).name for i in candidates)
        self.choices.append(names)
        return next((i for i in candidates if game.state.definition(i).name == self.desired),
                    None)


class ComposerPlacementTests(unittest.TestCase):
    def game(self, pilot=None):
        data = (
            ("Conductor", ("Creature",), "{1}{G}", (), (), PLACEMENT),
            ("Enchanted Conductor", ("Creature", "Enchantment"), "{1}{G}", (), (), PLACEMENT),
            ("Forest", ("Land",), None, ("Forest",), ("Basic",), Behavior()),
            ("Plains", ("Land",), None, ("Plains",), ("Basic",), Behavior()),
            ("Scout", ("Creature",), "{G}", (), (), Behavior(draw_on_self_enter=1)),
            ("Enchanted Scout", ("Creature", "Enchantment"), "{G}", (), (), Behavior()),
            ("Watcher", ("Enchantment",), "{1}", (), (),
             Behavior(draw_on_enter_type="Land", draw_on_cast_type="Creature")),
            ("Captain", ("Creature",), "{5}", (), ("Legendary",), Behavior()),
        )
        definitions = tuple(CardDefinition(n, n, cost, types, ("G", "W"), (), "synthetic",
                            Coverage.SUPPORTED, subtypes=sub, supertypes=sup,
                            power="2" if "Creature" in types else None,
                            toughness="2" if "Creature" in types else None)
                            for n, types, cost, sub, sup, _ in data)
        main = tuple(row[0] for row in data[:-1]) + ("Forest",) * 92
        g = Game(Deck(main, ("Captain",), ()), CardCatalog(definitions),
                 {row[0]: row[-1] for row in data}, 17, fixed_order=main)
        g.state.turn = 3
        g.enter_phase(Phase.MAIN1)
        g._pilot = pilot or PlacementPilot()
        return g

    def find(self, game, name):
        return next(i for i in game.state.zones[Zone.HAND]
                    if game.state.definition(i).name == name)

    def put(self, game, name):
        i = self.find(game, name)
        game.state.move(i, Zone.HAND, Zone.BATTLEFIELD)
        return i

    def test_non_enchantment_self_entry_does_not_trigger(self):
        g = self.game()
        g._enter(self.find(g, "Conductor"), Zone.HAND)
        self.assertFalse(g.stack)
        self.assertEqual(g._pilot.choices, [])

    def test_enchantment_self_entry_can_place_land(self):
        pilot = PlacementPilot("Forest")
        g = self.game(pilot)
        forest = self.find(g, "Forest")
        g._enter(self.find(g, "Enchanted Conductor"), Zone.HAND)
        g.resolve_stack()
        self.assertIn(forest, g.state.permanents)
        self.assertTrue(g.state.permanents[forest].tapped)
        self.assertEqual(g.state.lands_played, 0)
        self.assertEqual(g.state.spells_cast, 0)

    def test_below_six_decline_and_land_only(self):
        pilot = PlacementPilot("Scout")
        g = self.game(pilot)
        conductor = self.put(g, "Conductor")
        g.create_tokens(ORNAMENT, 5, conductor)
        self.assertEqual(len(g.stack), 5)
        g.resolve_stack()
        self.assertEqual(pilot.choices, [("Forest", "Plains")] * 5)
        self.assertIn(self.find(g, "Scout"), g.state.zones[Zone.HAND])
        self.assertTrue(all(e["selected_id"] is None for e in g.events
                            if e["kind"] == "composer_place"))

    def test_exactly_six_creature_enters_tapped_and_etb_not_cast(self):
        pilot = PlacementPilot("Scout")
        g = self.game(pilot)
        conductor = self.put(g, "Conductor")
        self.put(g, "Watcher")
        scout = self.find(g, "Scout")
        g.create_tokens(ORNAMENT, 5, conductor)
        g.resolve_stack()
        self.assertIn(scout, g.state.permanents)
        self.assertTrue(g.state.permanents[scout].tapped)
        self.assertEqual(g.state.extra_draws, 1)
        self.assertEqual(g.state.spells_cast, 0)
        self.assertEqual(g.state.lands_played, 0)
        self.assertIn("Scout", pilot.choices[0])

    def test_threshold_rechecked_on_resolution_after_departure(self):
        pilot = PlacementPilot("Scout")
        g = self.game(pilot)
        conductor = self.put(g, "Conductor")
        tokens = g.create_tokens(ORNAMENT, 6, conductor)
        g.move_card(tokens[0], Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertEqual(pilot.choices, [("Forest", "Plains")] * 6)
        self.assertIn(self.find(g, "Scout"), g.state.zones[Zone.HAND])

    def test_source_departure_does_not_remove_trigger(self):
        pilot = PlacementPilot("Plains")
        g = self.game(pilot)
        conductor = self.put(g, "Conductor")
        g.create_tokens(ORNAMENT, 1, conductor)
        g.move_card(conductor, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        plains = self.find(g, "Plains")
        g.resolve_stack()
        self.assertIn(plains, g.state.permanents)
        self.assertTrue(g.state.permanents[plains].tapped)

    def test_simultaneous_copies_each_observe_both_entries(self):
        pilot = PlacementPilot()
        g = self.game(pilot)
        source = self.put(g, "Enchanted Conductor")
        copies = g.create_copies(source, 2, source)
        self.assertEqual(len(copies), 2)
        self.assertEqual(len(g.stack), 6)
        g.resolve_stack()
        self.assertEqual(len(pilot.choices), 6)
        self.assertEqual(g.state.lands_played, 0)

    def test_development_pilot_prefers_land_early_and_creature_later(self):
        g = self.game()
        pilot = DevelopmentPilot()
        conductor = self.put(g, "Conductor")
        names = ("Plains", "Scout", "Enchanted Scout")
        candidates = tuple(self.find(g, n) for n in names)
        self.assertEqual(pilot.choose_composer_placement(g, conductor, candidates), candidates[0])
        self.put(g, "Forest")
        for i in tuple(g.state.zones[Zone.LIBRARY])[:3]:
            g.state.move(i, Zone.LIBRARY, Zone.BATTLEFIELD)
        selected = pilot.choose_composer_placement(g, conductor, candidates)
        self.assertEqual(selected, candidates[1])

    def test_placed_enchantment_triggers_additional_placement(self):
        pilot = PlacementPilot("Enchanted Scout")
        g = self.game(pilot)
        conductor = self.put(g, "Conductor")
        scout = self.find(g, "Enchanted Scout")
        g.create_tokens(ORNAMENT, 6, conductor)
        g.resolve_stack()
        self.assertTrue(g.state.permanents[scout].tapped)
        self.assertEqual(len(pilot.choices), 7)
        self.assertEqual(g.state.spells_cast, 0)
        self.assertFalse(g.stack)


if __name__ == "__main__":
    unittest.main()
