"""Regression fixtures for search-to-battlefield, land allowances, and land Auras."""
from dataclasses import replace
import unittest

from commander_simulator.behaviors import Behavior, EffectSpec, LandAuraSpec, LandSearchSpec, TriggerSpec
from commander_simulator.cards import CardCatalog
from commander_simulator.demo import fixture
from commander_simulator.engine import Game
from commander_simulator.events import StackItem
from commander_simulator.game_state import Phase, Zone
from commander_simulator.mana import mana
from commander_simulator.pilot import DevelopmentPilot


class RecordingSearch(DevelopmentPilot):
    def __init__(self, name=None, *, fail=False):
        self.name = name
        self.fail = fail
        self.calls = []

    def choose_search_lands(self, game, candidates, maximum):
        self.calls.append((tuple(candidates), maximum))
        if self.fail:
            return ()
        eligible = [i for i in candidates if self.name is None or game.state.definition(i).name == self.name]
        return tuple(eligible[:maximum])


class LandRampTests(unittest.TestCase):
    def game(self, initial=(), changes=None, metadata=None, *, fresh=False, seed=42):
        deck, catalog, behaviors = fixture()
        for name, attrs in (changes or {}).items():
            key = catalog.resolve(name).card_id
            behaviors[key] = replace(behaviors[key], **attrs)
        default_metadata = {
            "Workshop Grove": {"supertypes": ("Basic",), "subtypes": ("Forest",)},
            "Ivory Meadow": {"supertypes": ("Basic",), "subtypes": ("Plains",)},
            "Twilight Field": {"subtypes": ("Forest", "Plains")},
        }
        definitions = tuple(
            replace(catalog.resolve(name), **{
                **default_metadata.get(name, {}), **(metadata or {}).get(name, {}),
            }) for name in dict.fromkeys(deck.main + deck.commanders)
        )
        catalog = CardCatalog(definitions)
        rest = list(deck.main)
        for name in initial:
            rest.remove(name)
        game = Game(deck, catalog, behaviors, seed, fixed_order=tuple(initial) + tuple(rest))
        if not fresh:
            game.state.turn = 3
            game.enter_phase(Phase.MAIN1)
        return game

    def card(self, game, name, zone=Zone.HAND):
        return next(i for i in game.state.zones[zone] if game.state.definition(i).name == name)

    def put(self, game, name):
        i = self.card(game, name)
        game.state.move(i, Zone.HAND, Zone.BATTLEFIELD)
        return i

    def actions(self, game, name):
        return tuple(a for a in game.legal_actions() if game.state.definition(a.instance_id).name == name)

    def cast(self, game, name, *, pilot=None, target=None, color=None):
        action = next(a for a in self.actions(game, name)
                      if a.target_id == target and a.chosen_color == color)
        game.execute(action, pilot=pilot)
        return action.instance_id

    def play_land(self, game, name):
        action = next(a for a in self.actions(game, name) if a.kind == "land")
        game.execute(action)
        return action.instance_id

    def land_actions(self, game):
        return tuple(a for a in game.legal_actions() if a.kind == "land")

    def source(self, game, i):
        return next(source for source in game.sources() if source.source_id == i)

    def test_basic_search_selects_from_library_shuffles_and_ignores_play_allowance(self):
        spec = LandSearchSpec(basic_only=True, enters_tapped=False)
        g = self.game(("Workshop Grove", "Workshop Grove", "Field Notes 0"),
                      {"Field Notes 0": {"draw_on_resolve": 0, "resolve_effects": (
                          EffectSpec("search_land", land_search=spec),
                      )}})
        self.put(g, "Workshop Grove")
        self.play_land(g, "Workshop Grove")
        before = tuple(g.state.zones[Zone.LIBRARY])
        pilot = RecordingSearch("Ivory Meadow")
        self.cast(g, "Field Notes 0", pilot=pilot)
        self.assertEqual(len(pilot.calls), 1)
        candidates, maximum = pilot.calls[0]
        self.assertEqual(maximum, 1)
        self.assertTrue(candidates)
        self.assertTrue(all("Basic" in g.state.definition(i).supertypes for i in candidates))
        self.assertTrue(set(candidates) <= set(before))
        selected = next(i for i in candidates if g.state.definition(i).name == "Ivory Meadow")
        self.assertIn(selected, g.state.zones[Zone.BATTLEFIELD])
        self.assertTrue(self.source(g, selected).available)
        self.assertEqual(g.state.lands_played, 1)
        self.assertEqual(self.land_actions(g), ())
        library = g.state.zones[Zone.LIBRARY]
        self.assertEqual(set(library), set(before) - {selected})
        self.assertNotEqual(library, [i for i in before if i != selected])
        self.assertEqual(sum(e["kind"] == "shuffle" for e in g.events), 1)
        g.state.assert_invariants()

    def test_forest_search_can_find_nonbasic_but_respects_its_own_tapped_entry(self):
        spec = LandSearchSpec(subtypes=("Forest",), basic_only=False, enters_tapped=False)
        g = self.game(("Workshop Grove", "Workshop Grove", "Field Notes 0"),
                      {"Field Notes 0": {"draw_on_resolve": 0, "resolve_effects": (
                          EffectSpec("search_land", land_search=spec),
                      )}})
        self.put(g, "Workshop Grove")
        self.put(g, "Workshop Grove")
        pilot = RecordingSearch("Twilight Field")
        self.cast(g, "Field Notes 0", pilot=pilot)
        candidates, _ = pilot.calls[0]
        self.assertTrue(all("Forest" in g.state.definition(i).subtypes for i in candidates))
        selected = self.card(g, "Twilight Field", Zone.BATTLEFIELD)
        self.assertNotIn("Basic", g.state.definition(selected).supertypes)
        self.assertTrue(g.state.permanents[selected].tapped)
        self.assertEqual(g.state.lands_played, 0)
        self.assertFalse(self.source(g, selected).available)

    def test_search_can_force_tapped_and_find_multiple_lands(self):
        spec = LandSearchSpec(basic_only=True, enters_tapped=True)
        g = self.game(("Workshop Grove", "Workshop Grove", "Field Notes 0"),
                      {"Field Notes 0": {"draw_on_resolve": 0, "resolve_effects": (
                          EffectSpec("search_land", amount=2, land_search=spec),
                      )}})
        self.put(g, "Workshop Grove")
        self.put(g, "Workshop Grove")
        pilot = RecordingSearch("Ivory Meadow")
        self.cast(g, "Field Notes 0", pilot=pilot)
        self.assertEqual(pilot.calls[0][1], 2)
        lands = [i for i in g.state.zones[Zone.BATTLEFIELD] if g.state.definition(i).name == "Ivory Meadow"]
        self.assertEqual(len(lands), 2)
        self.assertTrue(all(g.state.permanents[i].tapped for i in lands))
        self.assertEqual(g.state.lands_played, 0)
        self.assertEqual(sum(e["kind"] == "shuffle" for e in g.events), 1)

    def test_empty_search_and_deliberate_fail_both_shuffle(self):
        for subtype, decline in (("Island", False), ("Forest", True)):
            with self.subTest(subtype=subtype, decline=decline):
                spec = LandSearchSpec(subtypes=(subtype,))
                g = self.game(("Workshop Grove", "Workshop Grove", "Field Notes 0"),
                              {"Field Notes 0": {"draw_on_resolve": 0, "resolve_effects": (
                                  EffectSpec("search_land", land_search=spec),
                              )}})
                self.put(g, "Workshop Grove")
                self.put(g, "Workshop Grove")
                before = tuple(g.state.zones[Zone.LIBRARY])
                pilot = RecordingSearch(fail=decline)
                self.cast(g, "Field Notes 0", pilot=pilot)
                self.assertEqual(set(before), set(g.state.zones[Zone.LIBRARY]))
                self.assertNotEqual(before, tuple(g.state.zones[Zone.LIBRARY]))
                self.assertEqual(sum(e["kind"] == "shuffle" for e in g.events), 1)
                self.assertEqual(len(g.state.zones[Zone.BATTLEFIELD]), 2)
                self.assertIsNone(g.state.outcome)

    def test_search_subtypes_are_alternatives_and_land_triggers_queue_as_batch(self):
        class RecordingPilot(RecordingSearch):
            def __init__(self):
                super().__init__()
                self.batch_sizes = []

            def order_triggers(self, game, pending):
                self.batch_sizes.append(len(pending))
                return super().order_triggers(game, pending)

        spec = LandSearchSpec(subtypes=("Forest", "Plains"))
        g = self.game(
            ("Workshop Grove", "Workshop Grove", "Garden Ornament 0", "Field Notes 0"),
            {"Garden Ornament 0": {"triggers": (TriggerSpec("enter", "gain_life", "Land"),)},
             "Field Notes 0": {"draw_on_resolve": 0, "resolve_effects": (
                 EffectSpec("search_land", amount=2, land_search=spec),
             )}},
        )
        self.put(g, "Workshop Grove")
        self.put(g, "Workshop Grove")
        self.put(g, "Garden Ornament 0")
        pilot = RecordingPilot()
        self.cast(g, "Field Notes 0", pilot=pilot)
        names = {g.state.definition(i).name for i in pilot.calls[0][0]}
        self.assertEqual(names, {"Workshop Grove", "Ivory Meadow", "Twilight Field"})
        self.assertEqual(pilot.batch_sizes, [2])
        self.assertEqual(g.state.life, 42)

    def test_invalid_search_choice_does_not_mutate_library(self):
        class Duplicate(DevelopmentPilot):
            def choose_search_lands(self, game, candidates, maximum):
                return (candidates[0], candidates[0])

        g = self.game(("Workshop Grove", "Workshop Grove", "Field Notes 0"),
                      {"Field Notes 0": {"draw_on_resolve": 0, "resolve_effects": (
                          EffectSpec("search_land", amount=2, land_search=LandSearchSpec()),
                      )}})
        self.put(g, "Workshop Grove")
        self.put(g, "Workshop Grove")
        before = tuple(g.state.zones[Zone.LIBRARY])
        with self.assertRaisesRegex(ValueError, "Invalid land search choice"):
            self.cast(g, "Field Notes 0", pilot=Duplicate())
        self.assertEqual(tuple(g.state.zones[Zone.LIBRARY]), before)
        self.assertFalse(any(e["kind"] == "shuffle" for e in g.events))

    def test_land_enter_trigger_also_sees_search_result(self):
        g = self.game(
            ("Workshop Grove", "Ivory Meadow", "Garden Ornament 0", "Garden Ornament 1"),
            {"Garden Ornament 0": {"triggers": (TriggerSpec("enter", "gain_life", "Land"),)},
             "Garden Ornament 1": {"triggers": (TriggerSpec("self_enter", "search_land",
                 land_search=LandSearchSpec(subtypes=("Forest",))),)}},
        )
        self.put(g, "Workshop Grove")
        self.put(g, "Ivory Meadow")
        self.put(g, "Garden Ornament 0")
        self.cast(g, "Garden Ornament 1", pilot=RecordingSearch("Workshop Grove"))
        self.assertEqual(g.state.life, 41)
        self.assertEqual(g.state.lands_played, 0)

    def test_chosen_color_aura_targets_forest_and_adds_that_mana(self):
        g = self.game(
            ("Workshop Grove", "Ivory Meadow", "Twilight Field", "Garden Ornament 0", "Archivist 0"),
            {"Garden Ornament 0": {"land_aura": LandAuraSpec(land_subtype="Forest", choose_color=True)}},
            {"Garden Ornament 0": {"subtypes": ("Aura",), "mana_cost": "{G}"}},
        )
        forest = self.put(g, "Workshop Grove")
        plains = self.put(g, "Ivory Meadow")
        dual = self.put(g, "Twilight Field")
        g.state.permanents[dual].tapped = True
        options = self.actions(g, "Garden Ornament 0")
        self.assertEqual({a.target_id for a in options}, {forest, dual})
        self.assertNotIn(plains, {a.target_id for a in options})
        self.assertEqual({a.chosen_color for a in options if a.target_id == forest}, set("WUBRG"))
        aura = self.cast(g, "Garden Ornament 0", target=forest, color="W")
        self.assertEqual(g.state.permanents[aura].attached_to, forest)
        self.assertEqual(g.state.permanents[aura].attached_to_version, g.state.zone_versions[forest])
        self.assertEqual(g.state.permanents[aura].chosen_color, "W")
        # Paying for the spell can tap its intended host; the bonus belongs
        # to that host's next mana activation, not to a separate Aura source.
        g.state.permanents[forest].tapped = False
        self.assertEqual(self.source(g, forest).options, (mana("G", "W"),))
        self.assertNotIn(aura, {s.source_id for s in g.sources()})
        action = self.actions(g, "Archivist 0")[0]
        self.assertEqual(len(action.payment.activations), 1)
        self.assertEqual(action.payment.activations[0].source_id, forest)

    def test_aura_attachment_and_color_are_established_before_etb_triggers(self):
        class RecordAttachment(DevelopmentPilot):
            def __init__(self):
                self.observed = []

            def choose_aura_color(self, game, aura_id, target_id, proposed):
                # The color is an entry choice, not a cast target.
                return "B"

            def order_triggers(self, game, pending):
                for item in pending:
                    permanent = game.state.permanents[item.source_id]
                    source = next(s for s in game.sources() if s.source_id == permanent.attached_to)
                    self.observed.append((permanent.attached_to, permanent.chosen_color, source.options))
                return super().order_triggers(game, pending)

        g = self.game(
            ("Workshop Grove", "Garden Ornament 0"),
            {"Garden Ornament 0": {"land_aura": LandAuraSpec(choose_color=True),
                                   "triggers": (TriggerSpec("self_enter", "gain_life"),)}},
            {"Garden Ornament 0": {"subtypes": ("Aura",), "mana_cost": "{G}"}},
        )
        land = self.put(g, "Workshop Grove")
        pilot = RecordAttachment()
        aura = self.cast(g, "Garden Ornament 0", target=land, color="W", pilot=pilot)
        self.assertEqual(pilot.observed, [(land, "B", (mana("G", "B"),))])
        self.assertEqual(g.state.permanents[aura].chosen_color, "B")
        self.assertEqual(g.state.life, 41)

    def test_stacked_aura_bonuses_combine_on_one_activation_and_old_source_removal(self):
        aura = LandAuraSpec(bonus_options=(mana("G"),))
        g = self.game(
            ("Workshop Grove", "Ivory Meadow", "Twilight Field", "Garden Ornament 0",
             "Garden Ornament 1", "Field Notes 0"),
            {"Garden Ornament 0": {"land_aura": aura}, "Garden Ornament 1": {
                "land_aura": LandAuraSpec(bonus_options=(mana("W"), mana("G")))},
             "Field Notes 0": {"draw_on_resolve": 0}},
            {name: {"subtypes": ("Aura",), "mana_cost": "{G}"} for name in (
                "Garden Ornament 0", "Garden Ornament 1")},
        )
        forest = self.put(g, "Workshop Grove")
        self.put(g, "Ivory Meadow")
        dual = self.put(g, "Twilight Field")
        first = self.cast(g, "Garden Ornament 0", target=dual)
        second = self.cast(g, "Garden Ornament 1", target=dual)
        g.enter_phase(Phase.MAIN2)  # Discard leftover mana from the prior aura cast.
        g.state.permanents[dual].tapped = False
        self.assertEqual(set(self.source(g, dual).options), {
            mana("W", "G", "W"), mana("W", "G", "G"), mana("G", "G", "G"),
        })
        self.assertTrue(all(s.source_id not in (first, second) for s in g.sources()))
        action = self.actions(g, "Field Notes 0")[0]
        self.assertEqual(len(action.payment.activations), 1)
        self.assertEqual(action.payment.activations[0].source_id, dual)
        g.move_card(first, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertEqual(set(self.source(g, dual).options), {
            mana("W", "W"), mana("W", "G"), mana("G", "G"),
        })
        self.assertEqual(self.source(g, forest).options, (mana("G"),))

    def test_aura_goes_to_graveyard_when_host_leaves_and_returns(self):
        g = self.game(
            ("Workshop Grove", "Garden Ornament 0"),
            {"Garden Ornament 0": {"land_aura": LandAuraSpec(bonus_options=(mana("G"),))}},
            {"Garden Ornament 0": {"subtypes": ("Aura",), "mana_cost": "{G}"}},
        )
        land = self.put(g, "Workshop Grove")
        aura = self.cast(g, "Garden Ornament 0", target=land)
        old_version = g.state.zone_versions[land]
        g.move_card(land, Zone.BATTLEFIELD, Zone.EXILE)
        g.resolve_stack()
        self.assertIn(aura, g.state.zones[Zone.GRAVEYARD])
        g.move_card(land, Zone.EXILE, Zone.BATTLEFIELD)
        g.resolve_stack()
        self.assertGreater(g.state.zone_versions[land], old_version)
        self.assertEqual(self.source(g, land).options, (mana("G"),))
        g.state.assert_invariants()

    def test_aura_spell_fizzles_when_target_changes_zone_version(self):
        g = self.game(
            ("Workshop Grove", "Garden Ornament 0"),
            {"Garden Ornament 0": {"land_aura": LandAuraSpec(bonus_options=(mana("G"),))}},
            {"Garden Ornament 0": {"subtypes": ("Aura",), "mana_cost": "{G}"}},
        )
        land = self.put(g, "Workshop Grove")
        aura = self.card(g, "Garden Ornament 0")
        old_version = g.state.zone_versions[land]
        # Model a target changing identity while the Aura spell is waiting.
        # Normal solo cast/execute resolves the stack without an opponent.
        g.state.move(aura, Zone.HAND, Zone.RESOLVING)
        g.stack.append(StackItem(0, "spell", aura, aura, target_id=land,
                                 target_version=old_version))
        g.state.move(land, Zone.BATTLEFIELD, Zone.EXILE)
        g.state.move(land, Zone.EXILE, Zone.BATTLEFIELD)
        g.resolve_stack()
        self.assertIn(aura, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(self.source(g, land).options, (mana("G"),))
        self.assertTrue(any(e["kind"] == "aura_fizzled" for e in g.events))

    def test_aura_copy_requires_opt_in_but_noncast_entry_is_supported(self):
        for copy in (True, False):
            with self.subTest(copy=copy):
                g = self.game(
                    ("Workshop Grove", "Garden Ornament 0"),
                    {"Garden Ornament 0": {"land_aura": LandAuraSpec(bonus_options=(mana("G"),))}},
                    {"Garden Ornament 0": {"subtypes": ("Aura",), "mana_cost": "{G}"}},
                )
                host = self.put(g, "Workshop Grove")
                if copy:
                    aura = self.cast(g, "Garden Ornament 0", target=host)
                    self.assertEqual(g.create_copies(aura, 1, aura), ())
                    self.assertFalse(any(g.state.cards[i].is_token for i in g.state.permanents))
                    self.assertEqual(g.state.outcome, "review_required")
                else:
                    aura = self.card(g, "Garden Ornament 0")
                    g.move_card(aura, Zone.HAND, Zone.BATTLEFIELD)
                    self.assertIn(aura, g.state.zones[Zone.BATTLEFIELD])
                    self.assertEqual(g.state.permanents[aura].attached_to, host)
                    self.assertIsNone(g.state.outcome)

    def test_extra_land_plays_stack_and_removing_grant_does_not_rewind(self):
        g = self.game(
            ("Workshop Grove", "Ivory Meadow", "Twilight Field", "Garden Ornament 0",
             "Garden Ornament 1"),
            {"Garden Ornament 0": {"extra_land_plays": 1},
             "Garden Ornament 1": {"extra_land_plays": 1}},
        )
        self.play_land(g, "Workshop Grove")
        self.assertEqual(self.land_actions(g), ())
        first = self.put(g, "Garden Ornament 0")
        second = self.put(g, "Garden Ornament 1")
        self.play_land(g, "Ivory Meadow")
        self.assertTrue(self.land_actions(g))
        g.move_card(second, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertEqual(self.land_actions(g), ())
        g.move_card(first, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertEqual(g.state.lands_played, 2)
        self.assertEqual(self.land_actions(g), ())
        g.state.assert_invariants()

    def test_non_aura_copy_keeps_extra_land_play_grant(self):
        g = self.game(
            ("Workshop Grove", "Ivory Meadow", "Twilight Field", "Garden Ornament 0"),
            {"Garden Ornament 0": {"extra_land_plays": 1, "copyable": True}},
        )
        extra = self.put(g, "Garden Ornament 0")
        token, = g.create_copies(extra, 1, extra)
        g.resolve_stack()
        self.assertTrue(g.state.cards[token].is_token)
        self.play_land(g, "Workshop Grove")
        self.play_land(g, "Ivory Meadow")
        self.assertTrue(self.land_actions(g))
        self.play_land(g, "Twilight Field")
        self.assertEqual(g.state.lands_played, 3)
        self.assertEqual(self.land_actions(g), ())
        g.state.assert_invariants()

    def test_all_basic_land_types_grants_colors_without_changing_library(self):
        g = self.game(
            ("Workshop Grove", "Ivory Meadow", "Garden Ornament 0", "Garden Ornament 1", "Field Notes 0"),
            {"Garden Ornament 0": {"all_basic_land_types": True},
             "Garden Ornament 1": {"land_aura": LandAuraSpec(land_subtype="Forest", bonus_options=(mana("G"),))},
             "Field Notes 0": {"draw_on_resolve": 0, "resolve_effects": (
                 EffectSpec("search_land", land_search=LandSearchSpec(subtypes=("Island",))),)}},
            {"Garden Ornament 1": {"subtypes": ("Aura",), "mana_cost": "{G}"}},
        )
        forest = self.put(g, "Workshop Grove")
        plains = self.put(g, "Ivory Meadow")
        dryad = self.put(g, "Garden Ornament 0")
        self.assertEqual(set(self.source(g, forest).options), {mana(c) for c in "WUBRG"})
        self.assertEqual(set(self.source(g, plains).options), {mana(c) for c in "WUBRG"})
        self.assertIn(plains, {a.target_id for a in self.actions(g, "Garden Ornament 1")})
        aura = self.cast(g, "Garden Ornament 1", target=plains)
        self.assertEqual(set(self.source(g, plains).options), {mana(c, "G") for c in "WUBRG"})
        g.state.permanents[forest].tapped = False
        g.state.permanents[plains].tapped = False
        before = tuple(g.state.zones[Zone.BATTLEFIELD])
        self.cast(g, "Field Notes 0", pilot=RecordingSearch())
        self.assertEqual(tuple(g.state.zones[Zone.BATTLEFIELD]), before)
        g.move_card(dryad, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn(aura, g.state.zones[Zone.GRAVEYARD], "Host lost the required Forest type")
        self.assertEqual(self.source(g, plains).options, (mana("W"),))

    def test_land_ramp_spec_validation(self):
        cases = (
            lambda: LandAuraSpec(),
            lambda: LandAuraSpec(choose_color=True, bonus_options=(mana("G"),)),
            lambda: LandAuraSpec(land_subtype="", bonus_options=(mana("G"),)),
            lambda: LandAuraSpec(bonus_options=(mana(),)),
            lambda: LandSearchSpec(basic_only=1),
            lambda: LandSearchSpec(enters_tapped=1),
            lambda: LandSearchSpec(subtypes=("Forest", "Forest")),
            lambda: LandSearchSpec(subtypes=("",)),
            lambda: LandSearchSpec(subtypes=["Forest"]),
            lambda: EffectSpec("search_land"),
            lambda: EffectSpec("draw", land_search=LandSearchSpec()),
            lambda: TriggerSpec("self_enter", "search_land"),
            lambda: Behavior(extra_land_plays=-1),
            lambda: Behavior(extra_land_plays=True),
            lambda: Behavior(all_basic_land_types=1),
        )
        for index, construct in enumerate(cases):
            with self.subTest(index=index), self.assertRaises(ValueError):
                construct()

    def test_seeded_search_and_ramp_replay_is_deterministic(self):
        initial = ("Workshop Grove", "Workshop Grove", "Ivory Meadow", "Field Notes 0",
                   "Garden Ornament 0", "Garden Ornament 1", "Archivist 0")
        changes = {
            "Field Notes 0": {"draw_on_resolve": 0, "resolve_effects": (
                EffectSpec("search_land", land_search=LandSearchSpec(basic_only=True, enters_tapped=True)),
            )},
            "Garden Ornament 0": {"land_aura": LandAuraSpec(land_subtype="Forest", choose_color=True)},
            "Garden Ornament 1": {"extra_land_plays": 1},
        }
        meta = {"Garden Ornament 0": {"subtypes": ("Aura",), "mana_cost": "{G}"}}
        a = self.game(initial, changes, meta, fresh=True)
        b = self.game(initial, changes, meta, fresh=True)
        first = a.run(DevelopmentPilot(), turns=8)
        second = b.run(DevelopmentPilot(), turns=8)
        self.assertEqual(first, second)
        self.assertEqual(first["outcome"], "horizon")
        self.assertTrue(any(e["kind"] == "shuffle" for e in first["events"]))
        self.assertTrue(any(e["kind"] == "attach" for e in first["events"]))
        a.state.assert_invariants()


if __name__ == "__main__":
    unittest.main()
