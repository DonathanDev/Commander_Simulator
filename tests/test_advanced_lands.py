"""Regression tests for conditional land entry, mandatory bounce, scry and cycling."""
import unittest

from commander_simulator.behaviors import Behavior, EffectSpec, LandEntrySpec, LandSearchSpec
from commander_simulator.cards import CardCatalog, CardDefinition, Coverage
from commander_simulator.curated import reviewed_behaviors
from commander_simulator.deck import Deck
from commander_simulator.engine import Game
from commander_simulator.game_state import Phase, Zone
from commander_simulator.mana import mana
from commander_simulator.pilot import DevelopmentPilot

COMMANDER = "Fixture Captain"

class ChoicePilot(DevelopmentPilot):
    def __init__(self, *, pay=True, reveal=True, bottom=True, search_names=()):
        self.pay = pay
        self.reveal = reveal
        self.bottom = bottom
        self.search_names = search_names
        self.seen = []

    def choose_pay_entry_life(self, g, source, cost, forced):
        return self.pay

    def choose_reveal_land(self, g, source, candidates, forced):
        self.seen.append(candidates)
        return candidates[0] if self.reveal else None

    def choose_scry_bottom(self, g, top):
        self.seen.append(top)
        return self.bottom

    def choose_search_lands(self, g, candidates, maximum):
        return tuple(next(i for i in candidates if g.state.definition(i).name == name)
                     for name in self.search_names)

class AdvancedLandTests(unittest.TestCase):
    def game(self, initial, library=()):
        definitions, behaviors = [], {}
        reviewed = reviewed_behaviors(tuple("WBG"))
        def add(name, types, subtypes=(), supertypes=(), cost=None, identity=(), behavior=None):
            definitions.append(CardDefinition(name, name, cost, types, tuple(identity), (),
                "synthetic-advanced-land-fixture", Coverage.SUPPORTED,
                subtypes=subtypes, supertypes=supertypes,
                power="2" if "Creature" in types else None,
                toughness="2" if "Creature" in types else None))
            behaviors[name] = behavior if behavior is not None else reviewed[name]

        for name, identity in (("Forest","G"),("Plains","W"),("Swamp","B")):
            add(name, ("Land",), (name,), ("Basic",), identity=identity)
        for name, subtypes, identity in (
            ("Canopy Vista", ("Forest","Plains"), "GW"),
            ("Temple Garden", ("Forest","Plains"), "GW"),
            ("Overgrown Tomb", ("Forest","Swamp"), "GB"),
            ("Godless Shrine", ("Plains","Swamp"), "WB"),
            ("Indatha Triome", ("Plains","Swamp","Forest"), "WBG"),
            ("Fortified Village", (), "GW"), ("Necroblossom Snarl", (), "BG"),
            ("Shineshadow Snarl", (), "WB"), ("Golgari Rot Farm", (), "BG"),
            ("Selesnya Sanctuary", (), "GW"), ("Temple of Plenty", (), "GW"),
        ):
            add(name, ("Land",), subtypes, identity=identity)
        add("Wild Growth", ("Enchantment",), ("Aura",), cost="{G}", identity="G")
        add("Search Pair", ("Sorcery",), cost="{1}", behavior=Behavior(
            resolve_effects=(EffectSpec("search_land", 2, land_search=LandSearchSpec(subtypes=("Forest","Plains"))),)))
        add("Search Tapped", ("Sorcery",), cost="{1}", behavior=Behavior(
            resolve_effects=(EffectSpec("search_land", land_search=LandSearchSpec(subtypes=("Forest",), enters_tapped=True)),)))
        add(COMMANDER, ("Creature",), cost="{5}", identity="WBG", behavior=Behavior())
        initial = tuple(initial) + ("Forest",)*(7-len(initial))
        main = initial + tuple(library)
        main += ("Forest",)*(99-len(main))
        g = Game(Deck(main, (COMMANDER,), ()), CardCatalog(tuple(definitions)), behaviors, 7, fixed_order=main)
        g.state.turn = 3
        g.enter_phase(Phase.MAIN1)
        return g

    def card(self, g, name, zone=Zone.HAND):
        return next(i for i in g.state.zones[zone] if g.state.definition(i).name == name)

    def put(self, g, name, *, tapped=False):
        i = self.card(g, name)
        g.state.move(i, Zone.HAND, Zone.BATTLEFIELD, tapped=tapped)
        return i

    def play(self, g, name, pilot=None, kind="land"):
        i = self.card(g, name)
        a = next(a for a in g.legal_actions() if a.instance_id == i and a.kind == kind)
        g.execute(a, pilot=pilot)
        return i

    def test_entry_spec_rejects_invalid_combinations(self):
        for kwargs in ({}, {"pay_life":2,"basic_count":2}, {"reveal_subtypes":("Zombie",)}, {"pay_life":True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                LandEntrySpec(**kwargs)
        with self.assertRaises(ValueError):
            Behavior(enters_tapped=True, land_entry=LandEntrySpec(pay_life=2))

    def test_shock_payment_decline_and_insufficient_life(self):
        for pay, life, expected_life, tapped in [(True,40,38,False),(False,40,40,True),(True,1,1,True)]:
            with self.subTest(pay=pay,life=life):
                g = self.game(("Temple Garden",))
                g.state.life = life
                i = self.play(g, "Temple Garden", ChoicePilot(pay=pay))
                self.assertEqual(g.state.life, expected_life)
                self.assertEqual(g.state.permanents[i].tapped, tapped)
                self.assertEqual(g.state.lands_played, 1)

    def test_shock_pay_exactly_two_loses_at_boundary(self):
        g = self.game(("Godless Shrine",))
        g.state.life = 2
        i = self.play(g, "Godless Shrine", ChoicePilot(pay=True))
        self.assertFalse(g.state.permanents[i].tapped)
        self.assertEqual(g.state.outcome, "life_loss")
        self.assertEqual(g.state.life, 0)

    def test_forced_tapped_search_even_if_shock_paid(self):
        for pay in (True,False):
            g = self.game(("Search Tapped","Forest"), ("Overgrown Tomb",))
            self.put(g, "Forest")
            self.play(g, "Search Tapped", ChoicePilot(pay=pay,search_names=("Overgrown Tomb",)), kind="cast")
            i = self.card(g, "Overgrown Tomb", Zone.BATTLEFIELD)
            self.assertTrue(g.state.permanents[i].tapped)
            self.assertEqual(g.state.life, 38 if pay else 40)
            self.assertEqual(g.state.lands_played, 0)

    def test_reveal_can_use_nonbasic_subtype_not_mana_color(self):
        g = self.game(
            ("Fortified Village","Temple Garden","Necroblossom Snarl","Shineshadow Snarl",
             "Temple of Plenty","Golgari Rot Farm","Selesnya Sanctuary"))
        p = ChoicePilot()
        i = self.play(g, "Fortified Village", p)
        self.assertFalse(g.state.permanents[i].tapped)
        self.assertEqual([g.state.definition(k).name for k in p.seen[0]], ["Temple Garden"])
        self.assertIn(self.card(g, "Temple Garden"), g.state.zones[Zone.HAND])

    def test_reveal_decline_or_no_legal_card_enters_tapped(self):
        g = self.game(("Necroblossom Snarl","Forest"))
        i = self.play(g, "Necroblossom Snarl", ChoicePilot(reveal=False))
        self.assertTrue(g.state.permanents[i].tapped)
        g = self.game(("Shineshadow Snarl","Forest","Forest","Forest","Forest","Forest","Forest"))
        i = self.play(g, "Shineshadow Snarl", ChoicePilot())
        self.assertTrue(g.state.permanents[i].tapped)

    def test_vista_counts_basic_supertype_not_subtype(self):
        for second, expected in (("Forest",False),("Temple Garden",True)):
            g = self.game(("Canopy Vista","Plains",second))
            self.put(g,"Plains")
            self.put(g,second)
            i = self.play(g,"Canopy Vista")
            self.assertEqual(g.state.permanents[i].tapped, expected)

    def test_simultaneous_search_does_not_count_new_basic(self):
        g = self.game(("Search Pair","Forest"), ("Plains","Canopy Vista"))
        self.put(g,"Forest")
        self.play(g,"Search Pair",ChoicePilot(search_names=("Plains","Canopy Vista")),kind="cast")
        i = self.card(g,"Canopy Vista",Zone.BATTLEFIELD)
        self.assertTrue(g.state.permanents[i].tapped)
        self.assertEqual(g.state.lands_played,0)
        self.assertTrue(any(e["kind"] == "shuffle" for e in g.events))

    def test_bounce_land_can_return_itself_and_uses_play(self):
        g = self.game(("Golgari Rot Farm",))
        i = self.play(g,"Golgari Rot Farm",DevelopmentPilot())
        self.assertIn(i,g.state.zones[Zone.HAND])
        self.assertEqual(g.state.lands_played,1)
        self.assertEqual(g.state.zone_versions[i],2)
        self.assertFalse(any(a.kind == "land" for a in g.legal_actions()))

    def test_bounce_land_returns_other_and_aura_falls_off(self):
        g = self.game(("Forest","Wild Growth","Selesnya Sanctuary"))
        forest = self.put(g,"Forest")
        aura = self.play(g,"Wild Growth",DevelopmentPilot(),kind="cast")
        self.assertEqual(g.state.permanents[aura].attached_to,forest)
        i = self.play(g,"Selesnya Sanctuary",DevelopmentPilot())
        self.assertIn(forest,g.state.zones[Zone.HAND])
        self.assertIn(aura,g.state.zones[Zone.GRAVEYARD])
        self.assertTrue(g.state.permanents[i].tapped)
        self.assertEqual(g.state.lands_played,1)
        g.state.permanents[i].tapped = False
        source = next(s for s in g.sources() if s.source_id == i)
        self.assertEqual(source.options,(mana("G","W"),))

    def test_scry_bottom_or_keep_without_drawing(self):
        for bottom in (True,False):
            g = self.game(("Temple of Plenty",), ("Plains","Swamp"))
            top = g.state.zones[Zone.LIBRARY][0]
            before = len(g.state.zones[Zone.LIBRARY])
            p = ChoicePilot(bottom=bottom)
            self.play(g,"Temple of Plenty",p)
            self.assertEqual(p.seen,[top])
            self.assertEqual(len(g.state.zones[Zone.LIBRARY]),before)
            self.assertEqual(g.state.extra_draws,0)
            self.assertEqual(g.state.zones[Zone.LIBRARY][-1 if bottom else 0],top)

    def test_cycling_is_activation_not_cast_or_land_play(self):
        g = self.game(("Indatha Triome","Forest","Forest","Forest"), ("Plains",))
        for _ in range(3):
            self.put(g,"Forest")
        top = g.state.zones[Zone.LIBRARY][0]
        triome = self.play(g,"Indatha Triome",kind="cycle")
        self.assertIn(triome,g.state.zones[Zone.GRAVEYARD])
        self.assertIn(top,g.state.zones[Zone.HAND])
        self.assertEqual(g.state.mana_spent,3)
        self.assertEqual(g.state.extra_draws,1)
        self.assertEqual(g.state.spells_cast,0)
        self.assertEqual(g.state.lands_played,0)
        self.assertFalse(any(e["kind"] == "cast" for e in g.events))
        self.assertTrue(any(e["kind"] == "stack_resolve" and e["stack_kind"] == "cycle" for e in g.events))

    def test_invalid_reveal_rejected_before_entry_or_spending_play(self):
        class BadPilot(ChoicePilot):
            def choose_reveal_land(self,g,source,candidates,forced):
                return source
        g = self.game(("Fortified Village","Forest"))
        i = self.card(g,"Fortified Village")
        with self.assertRaises(ValueError):
            self.play(g,"Fortified Village",BadPilot())
        self.assertIn(i,g.state.zones[Zone.HAND])
        self.assertEqual(g.state.lands_played,0)

    def test_scry_empty_library_is_not_failed_draw(self):
        g = self.game(("Temple of Plenty",))
        for i in tuple(g.state.zones[Zone.LIBRARY]):
            g.state.move(i, Zone.LIBRARY, Zone.GRAVEYARD)
        self.play(g,"Temple of Plenty",ChoicePilot())
        self.assertIsNone(g.state.outcome)
        self.assertEqual(g.state.extra_draws,0)
        self.assertIsNone(next(e["looked_id"] for e in g.events if e["kind"] == "scry"))

    def test_cycle_requires_payment_and_does_not_consume_land_allowance(self):
        g = self.game(("Indatha Triome","Forest","Forest"))
        self.put(g,"Forest")
        self.put(g,"Forest")
        i = self.card(g,"Indatha Triome")
        self.assertFalse(any(a.kind == "cycle" and a.instance_id == i for a in g.legal_actions()))
        g.state.lands_played = 1
        self.assertFalse(any(a.instance_id == i for a in g.legal_actions()))

    def test_reveal_still_tapped_if_effect_forces_entry(self):
        g = self.game(("Fortified Village","Plains"))
        i = self.card(g,"Fortified Village")
        p = ChoicePilot()
        g._pilot = p
        g._enter(i,Zone.HAND,force_tapped=True)
        self.assertTrue(g.state.permanents[i].tapped)
        self.assertEqual(g.state.lands_played,0)
        self.assertTrue(p.seen)
