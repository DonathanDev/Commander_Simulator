"""Public library reveal, land-play permissions, and Courser landfall."""
import unittest
from commander_simulator.behaviors import Behavior
from commander_simulator.cards import CardCatalog, CardDefinition, Coverage
from commander_simulator.curated import reviewed_behaviors
from commander_simulator.deck import Deck
from commander_simulator.engine import Action, Game
from commander_simulator.game_state import Phase, Zone
from commander_simulator.mana import mana
from commander_simulator.pilot import DevelopmentPilot


COURSER = "Courser of Kruphix"
DRYAD = "Dryad of the Ilysian Grove"
DRAW = "Test Draw"
COMMANDER = "Test Commander"


class CourserTests(unittest.TestCase):
    def game(self, opening=(), library=(), pilot=None):
        data = {
            "Forest": (("Land",), None, "G", ("Forest",), ("Basic",), None),
            "Plains": (("Land",), None, "W", ("Plains",), ("Basic",), None),
            "Swamp": (("Land",), None, "B", ("Swamp",), ("Basic",), None),
            "Fortified Village": (("Land",), None, "WG", (), (), None),
            "Indatha Triome": (("Land",), None, "WBG", ("Plains","Swamp","Forest"), (), None),
            COURSER: (("Enchantment","Creature"), "{1}{G}{G}", "G", ("Centaur",), (), (2,4)),
            DRYAD: (("Enchantment","Creature"), "{2}{G}", "G", ("Nymph",), (), (2,4)),
            "Farseek": (("Sorcery",), "{1}{G}", "G", (), (), None),
            "Sterling Grove": (("Enchantment",), "{G}{W}", "GW", (), (), None),
            "Enchantress's Presence": (("Enchantment",), "{2}{G}", "G", (), (), None),
            DRAW: (("Sorcery",), "{1}{G}", "G", (), (), None),
            COMMANDER: (("Creature",), "{5}", "WBG", (), ("Legendary",), (3,3)),
        }
        definitions = []
        for name, (types, cost, colors, subs, supers, pt) in data.items():
            definitions.append(CardDefinition(name, name, cost, types, tuple(colors), (),
                "courser-fixture", Coverage.SUPPORTED, colors=tuple(colors), subtypes=subs,
                supertypes=supers, power=str(pt[0]) if pt else None,
                toughness=str(pt[1]) if pt else None))
        behaviors = reviewed_behaviors(tuple("WBG"))
        behaviors[COMMANDER] = Behavior()
        behaviors[DRAW] = Behavior(draw_on_resolve=2)
        main = tuple(opening) + ("Forest",) * (7 - len(opening)) + tuple(library)
        main += ("Forest",) * (99-len(main))
        g = Game(Deck(main, (COMMANDER,), ()), CardCatalog(tuple(definitions)), behaviors, 19,
                 fixed_order=main)
        g.state.turn = 4
        g._pilot = pilot or DevelopmentPilot()
        g.enter_phase(Phase.MAIN1)
        return g

    def find(self, g, name, zone=Zone.HAND):
        return next(i for i in g.state.zones[zone] if g.state.definition(i).name == name)

    def put(self, g, name):
        i = self.find(g, name)
        g.move_card(i, Zone.HAND, Zone.BATTLEFIELD)
        g.resolve_stack()
        return i

    def cast(self, g, name, pool):
        i = self.find(g, name)
        g.state.mana_pool = pool
        g.execute(next(a for a in g.legal_actions() if a.kind=="cast" and a.instance_id==i),
                  pilot=g._pilot)
        return i

    def top_action(self, g):
        return next(a for a in g.legal_actions() if a.land_from_library)

    def reveals(self, g):
        return [e for e in g.events if e["kind"]=="library_top_reveal"]

    def test_hidden_library_is_not_a_land_source(self):
        g = self.game((COURSER,), ("Forest",))
        self.assertIsNone(g.revealed_library_top())
        self.assertFalse(any(a.land_from_library for a in g.legal_actions()))
        self.assertEqual(self.reveals(g), [])
        with self.assertRaises(ValueError):
            g.execute(Action("land", g.state.zones[Zone.LIBRARY][0], land_from_library=True))

    def test_cast_courser_reveals_top_then_land_play_gains_life(self):
        g = self.game((COURSER,), ("Plains", "Swamp"))
        courser = self.cast(g, COURSER, mana("G","G","G"))
        top, next_top = g.state.zones[Zone.LIBRARY][:2]
        self.assertEqual(g.revealed_library_top(), top)
        self.assertEqual(self.reveals(g)[-1]["instance_id"], top)
        g.execute(self.top_action(g), pilot=g._pilot)
        self.assertIn(top, g.state.permanents)
        self.assertEqual(g.state.lands_played, 1)
        self.assertEqual(g.state.life, 41)
        self.assertEqual(g.state.spells_cast, 1)
        self.assertEqual(g.revealed_library_top(), next_top)
        self.assertFalse(any(a.kind=="land" for a in g.legal_actions()))
        play = next(e for e in g.events if e["kind"]=="decision" and e["instance_id"]==top)
        self.assertEqual(play["origin"],"library")
        self.assertTrue(any(e["kind"]=="gain_life" and e["source_id"]==courser for e in g.events))

    def test_play_from_hand_uses_same_allowance(self):
        g = self.game((COURSER, "Forest"), ("Plains",))
        self.put(g, COURSER)
        hand = self.find(g, "Forest")
        g.execute(next(a for a in g.legal_actions() if a.kind=="land" and a.instance_id==hand),
                  pilot=g._pilot)
        self.assertFalse(any(a.land_from_library for a in g.legal_actions()))
        self.assertEqual(g.state.life, 41)

    def test_dryad_extra_land_play_allows_two_top_lands_only(self):
        g = self.game((COURSER, DRYAD), ("Plains","Swamp","Forest"))
        self.put(g, COURSER)
        self.put(g, DRYAD)
        for _ in range(2):
            g.execute(self.top_action(g), pilot=g._pilot)
        self.assertEqual(g.state.lands_played, 2)
        self.assertEqual(g.state.life, 42)
        self.assertFalse(any(a.kind=="land" for a in g.legal_actions()))

    def test_revealed_nonland_is_not_castable_and_land_is_not_cyclable(self):
        g = self.game((COURSER,), ("Indatha Triome", DRAW))
        self.put(g, COURSER)
        top = g.revealed_library_top()
        g.state.mana_pool = mana("G","G","G")
        self.assertEqual([a.kind for a in g.legal_actions() if a.instance_id==top], ["land"])
        g.execute(self.top_action(g), pilot=g._pilot)
        self.assertEqual(g.state.definition(g.revealed_library_top()).name, DRAW)
        self.assertFalse(any(a.instance_id==g.revealed_library_top() for a in g.legal_actions()))

    def test_top_play_restricted_to_main_phase_empty_stack(self):
        g = self.game((COURSER,), ("Swamp",))
        self.put(g, COURSER)
        g.enter_phase(Phase.COMBAT)
        self.assertEqual(g.legal_actions(), ())
        g.enter_phase(Phase.MAIN2)
        self.assertIsNotNone(self.top_action(g))
        courser = self.find(g, COURSER, Zone.BATTLEFIELD)
        g.stack.append(g._item("trigger", courser, courser, effect=g.behavior(courser).triggers[0]))
        self.assertFalse(any(a.land_from_library for a in g.legal_actions()))
        g.stack.clear()

    def test_two_coursers_do_not_add_land_allowance_but_both_trigger(self):
        g = self.game((COURSER,), ("Plains","Swamp"))
        courser = self.put(g, COURSER)
        copy = g.create_copies(courser, 1, courser)[0]
        g.resolve_stack()
        g.move_card(courser, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        self.assertIsNotNone(g.revealed_library_top())
        # Original and copy plus landfall verified with source reentry.
        g.move_card(courser, Zone.GRAVEYARD, Zone.BATTLEFIELD)
        g.resolve_stack()
        g.execute(self.top_action(g), pilot=g._pilot)
        self.assertEqual(g.state.life, 42)
        self.assertEqual(g.land_play_limit(), 1)
        self.assertFalse(any(a.kind=="land" for a in g.legal_actions()))
        self.assertIn(copy, g.state.permanents)

    def test_departure_cancels_permission_and_reentry_reveals_again(self):
        g = self.game((COURSER,), ("Plains",))
        courser = self.put(g, COURSER)
        action = self.top_action(g)
        top = g.revealed_library_top()
        g.move_card(courser, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        self.assertIsNone(g.revealed_library_top())
        self.assertFalse(self.reveals(g)[-1]["active"])
        with self.assertRaises(ValueError):
            g.execute(action, pilot=g._pilot)
        g.move_card(courser, Zone.GRAVEYARD, Zone.BATTLEFIELD)
        self.assertEqual(self.reveals(g)[-1]["instance_id"], top)

    def test_top_draw_makes_prior_land_action_stale_even_if_now_in_hand(self):
        g = self.game((COURSER,), ("Plains","Swamp"))
        self.put(g, COURSER)
        prior = self.top_action(g)
        g.draw()
        self.assertIn(prior.instance_id, g.state.zones[Zone.HAND])
        with self.assertRaises(ValueError):
            g.execute(prior, pilot=g._pilot)
        self.assertIn(Action("land", prior.instance_id), g.legal_actions())

    def test_each_draw_reveals_the_next_card_even_inside_resolving_spell(self):
        g = self.game((COURSER,DRAW), ("Plains","Swamp","Forest"))
        self.put(g, COURSER)
        ids = g.state.zones[Zone.LIBRARY][:3]
        self.cast(g, DRAW, mana("G","G"))
        sequence = [(e["kind"],e["instance_id"]) for e in g.events
                    if e["kind"] in ("library_top_reveal","draw")]
        self.assertEqual(sequence, [
            ("library_top_reveal", ids[0]), ("draw", ids[0]),
            ("library_top_reveal", ids[1]), ("draw", ids[1]),
            ("library_top_reveal", ids[2])])

    def test_farseek_landfall_does_not_consume_land_play_and_reveals_after_shuffle(self):
        g = self.game((COURSER,"Farseek"), ("Plains", "Swamp"))
        self.put(g, COURSER)
        self.cast(g, "Farseek", mana("G","G"))
        self.assertEqual(g.state.life, 41)
        self.assertEqual(g.state.lands_played, 0)
        self.assertIsNotNone(self.top_action(g))
        shuffle = next(e for e in g.events if e["kind"]=="shuffle")
        self.assertGreater(self.reveals(g)[-1]["sequence"], shuffle["sequence"])
        self.assertEqual(self.reveals(g)[-1]["instance_id"],g.state.zones[Zone.LIBRARY][0])

    def test_top_land_choice_cannot_see_next_card_during_entry_replacement(self):
        class InspectPilot(DevelopmentPilot):
            observed = None
            def choose_reveal_land(self, game, instance, candidates, force_tapped):
                self.observed = game.revealed_library_top()
                return candidates[0]
        pilot = InspectPilot()
        g = self.game((COURSER,"Forest"), ("Fortified Village","Swamp"), pilot=pilot)
        self.put(g, COURSER)
        source, successor = g.state.zones[Zone.LIBRARY][:2]
        g.execute(self.top_action(g), pilot=g._pilot)
        self.assertEqual(pilot.observed, source)
        self.assertEqual(g.revealed_library_top(), successor)
        self.assertFalse(g.state.permanents[source].tapped)
        choice = next(e for e in g.events if e["kind"]=="land_entry_choice")
        self.assertGreater(self.reveals(g)[-1]["sequence"],choice["sequence"])

    def test_pilot_prefers_revealed_basic_land_to_equivalent_hand_land(self):
        g = self.game((COURSER,"Forest"), ("Forest",))
        self.put(g, COURSER)
        chosen, _ = g._pilot.choose(g,g.legal_actions())
        self.assertTrue(chosen.land_from_library)
        self.assertEqual(chosen.instance_id,g.revealed_library_top())

    def test_empty_revealed_library_does_not_deck_player_until_draw_attempt(self):
        g = self.game((COURSER,), ("Forest",))
        self.put(g, COURSER)
        for i in tuple(g.state.zones[Zone.LIBRARY])[1:]:
            g.state.move(i,Zone.LIBRARY,Zone.GRAVEYARD)
        g.execute(self.top_action(g), pilot=g._pilot)
        self.assertIsNone(g.revealed_library_top())
        self.assertTrue(self.reveals(g)[-1]["active"])
        self.assertIsNone(self.reveals(g)[-1]["instance_id"])
        self.assertIsNone(g.state.outcome)
        g.draw()
        self.assertEqual(g.state.outcome,"deck_out")


if __name__=="__main__":
    unittest.main()
