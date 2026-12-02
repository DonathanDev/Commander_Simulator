"""Regression fixtures for ordered compound effects, targeting, and modified copies."""
from dataclasses import replace
import unittest

from commander_simulator.behaviors import EffectSpec, TokenSpec, TriggerSpec
from commander_simulator.cards import CardCatalog
from commander_simulator.demo import fixture
from commander_simulator.engine import Game
from commander_simulator.game_state import Phase, Zone
from commander_simulator.pilot import DevelopmentPilot


SPIRIT = TokenSpec("Test Spirit", ("Creature", "Enchantment"), ("W",), 2, 2, ("Spirit",))
NYMPH = TokenSpec("Test Nymph", ("Creature", "Enchantment"), ("G",), 1, 1, ("Nymph",))


class GraveyardEffectsTests(unittest.TestCase):
    def game(self, initial, changes=None, metadata=None):
        deck, catalog, behaviors = fixture()
        for name, attrs in (changes or {}).items():
            key = catalog.resolve(name).card_id
            behaviors[key] = replace(behaviors[key], **attrs)
        if metadata:
            catalog = CardCatalog(tuple(
                replace(catalog.resolve(n), **metadata.get(n, {}))
                for n in dict.fromkeys(deck.main + deck.commanders)
            ))
        rest = list(deck.main)
        for name in initial:
            rest.remove(name)
        g = Game(deck, catalog, behaviors, 42, fixed_order=tuple(initial) + tuple(rest))
        g.state.turn = 3
        g.enter_phase(Phase.MAIN1)
        return g

    def card(self, g, name, zone=Zone.HAND):
        return next(i for i in g.state.zones[zone] if g.state.definition(i).name == name)

    def move(self, g, name, dest, source=Zone.HAND):
        instance = self.card(g, name, source)
        g.state.move(instance, source, dest)
        return instance

    def put(self, g, name):
        return self.move(g, name, Zone.BATTLEFIELD)

    def cast(self, g, name, pilot=None):
        i = self.card(g, name)
        action = next(a for a in g.legal_actions() if a.instance_id == i)
        g.execute(action, pilot=pilot or DevelopmentPilot())
        return i

    def tokens(self, g):
        return [i for i in g.state.zones[Zone.BATTLEFIELD] if g.state.cards[i].is_token]

    def test_sythis_like_compound_is_one_trigger_in_written_order(self):
        g = self.game(
            ("Archivist 0", "Ivory Meadow", "Workshop Grove", "Garden Ornament 0"),
            {"Archivist 0": {"draw_on_cast_type": None, "triggers": (
                TriggerSpec("cast", "gain_life", "Enchantment", then=(EffectSpec("draw"),)),
            )}},
        )
        observer = self.put(g, "Archivist 0")
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        spell = self.cast(g, "Garden Ornament 0")
        triggers = [e for e in g.events if e["kind"] == "trigger" and e["source_id"] == observer]
        self.assertEqual(len(triggers), 1)
        gain = next(e for e in g.events if e["kind"] == "gain_life" and e["source_id"] == observer)
        draw = next(e for e in g.events if e["kind"] == "draw" and e["source_id"] == observer)
        enter = next(e for e in g.events if e["kind"] == "enter" and e["instance_id"] == spell)
        self.assertLess(gain["sequence"], draw["sequence"])
        self.assertLess(draw["sequence"], enter["sequence"])
        self.assertEqual(g.state.life, 41)
        self.assertEqual(g.state.extra_draws, 1)

    def test_compound_events_defer_triggers_until_all_steps_complete(self):
        class RecordingPilot(DevelopmentPilot):
            def __init__(self):
                self.pools = []

            def order_triggers(self, game, pending):
                self.pools.append(tuple(pending))
                return tuple(i.item_id for i in pending)

        g = self.game(
            ("Archivist 0", "Observatory 0", "Ivory Meadow", "Workshop Grove", "Garden Ornament 0"),
            {"Archivist 0": {"draw_on_cast_type": None, "triggers": (
                TriggerSpec("cast", "create_token", "Enchantment", token=SPIRIT,
                            then=(EffectSpec("create_token", token=NYMPH), EffectSpec("gain_life"))),
            )}},
        )
        creator = self.put(g, "Archivist 0")
        observer = self.put(g, "Observatory 0")
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        pilot = RecordingPilot()
        self.cast(g, "Garden Ornament 0", pilot)
        pools = [pool for pool in pilot.pools if
                 any(item.source_id == observer and g.state.cards[item.subject_id].is_token for item in pool)]
        self.assertEqual(len(pools), 1, "Both ETB discoveries must be offered in one ordering pool")
        self.assertEqual(len(pools[0]), 2)
        self.assertEqual({item.subject_id for item in pools[0]}, set(self.tokens(g)))
        gain_seq = next(e["sequence"] for e in g.events
                        if e["kind"] == "gain_life" and e["source_id"] == creator)
        token_draws = [e for e in g.events if e["kind"] == "draw" and e["source_id"] == observer]
        self.assertEqual(len(token_draws), 3)
        self.assertTrue(all(e["sequence"] > gain_seq for e in token_draws))
        self.assertEqual(g.state.extra_draws, 3)

    def test_sorcery_can_mill_then_discard_in_written_order(self):
        class DiscardPilot(DevelopmentPilot):
            def discard(self, game):
                return next(i for i in game.state.zones[Zone.HAND]
                            if game.state.definition(i).name == "Garden Ornament 0")

        g = self.game(
            ("Field Notes 0", "Ivory Meadow", "Workshop Grove", "Garden Ornament 0"),
            {"Field Notes 0": {"draw_on_resolve": 0, "resolve_effects": (
                EffectSpec("mill", amount=2), EffectSpec("discard"),
            )}},
        )
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        milled = tuple(g.state.zones[Zone.LIBRARY][:2])
        discarded = self.card(g, "Garden Ornament 0")
        spell = self.cast(g, "Field Notes 0", DiscardPilot())
        self.assertEqual(tuple(g.state.zones[Zone.GRAVEYARD]), (*milled, discarded, spell))
        self.assertEqual(g.state.extra_draws, 0)
        self.assertEqual(g.state.spells_cast, 1)

    def test_graveyard_target_chosen_at_enqueue_and_not_reselected(self):
        class ChooseSecond(DevelopmentPilot):
            def __init__(self):
                self.calls = []

            def choose_graveyard_target(self, game, item, candidates):
                self.calls.append(tuple(candidates))
                return candidates[-1]

        g = self.game(
            ("Observatory 0", "Garden Ornament 0", "Garden Ornament 1"),
            {"Observatory 0": {"draw_on_enter_type": None, "triggers": (
                TriggerSpec("enter", "return_graveyard_hand", "Enchantment"),
            )}},
        )
        observer = self.put(g, "Observatory 0")
        first = self.move(g, "Garden Ornament 0", Zone.GRAVEYARD)
        second = self.move(g, "Garden Ornament 1", Zone.GRAVEYARD)
        pilot = ChooseSecond()
        g._pilot = pilot
        g.create_tokens(SPIRIT, 1, observer)
        self.assertEqual(len(g.stack), 1)
        queued = g.stack[0]
        self.assertEqual(set(pilot.calls[0]), {first, second})
        self.assertEqual(queued.target_id, pilot.calls[0][-1])
        # Same physical card leaves and reenters; it is no longer the targeted object.
        g.state.move(queued.target_id, Zone.GRAVEYARD, Zone.EXILE)
        g.state.move(queued.target_id, Zone.EXILE, Zone.GRAVEYARD)
        self.assertNotEqual(queued.target_version, g.state.zone_versions[queued.target_id])
        g.resolve_stack()
        self.assertEqual(len(pilot.calls), 1)
        self.assertEqual(set(g.state.zones[Zone.GRAVEYARD]), {first, second})
        self.assertEqual(g.state.outcome, None)

    def test_return_graveyard_card_to_hand(self):
        g = self.game(
            ("Observatory 0", "Garden Ornament 0"),
            {"Observatory 0": {"draw_on_enter_type": None, "triggers": (
                TriggerSpec("enter", "return_graveyard_hand", "Enchantment"),
            )}},
        )
        observer = self.put(g, "Observatory 0")
        returned = self.move(g, "Garden Ornament 0", Zone.GRAVEYARD)
        g.create_tokens(SPIRIT, 1, observer)
        self.assertEqual(g.stack[-1].target_id, returned)
        g.resolve_stack()
        self.assertIn(returned, g.state.zones[Zone.HAND])
        self.assertNotIn(returned, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(g.state.extra_draws, 0)

    def test_anikthea_style_copy_and_populate_preserve_modified_values(self):
        g = self.game(
            ("Garden Ornament 0", "Garden Ornament 1", "Garden Ornament 2", "Ivory Meadow", "Workshop Grove"),
            {
                "Garden Ornament 0": {"triggers": (
                    TriggerSpec("self_enter", "exile_enchantment_copy"),
                )},
                "Garden Ornament 1": {"copyable": True, "token_multiplier": 2},
                "Garden Ornament 2": {"triggers": (TriggerSpec("cast", "populate", "Enchantment"),)},
            },
            {"Garden Ornament 1": {"colors": ("W",), "subtypes": ("Shrine",)}},
        )
        original = self.move(g, "Garden Ornament 1", Zone.GRAVEYARD)
        self.put(g, "Garden Ornament 2")
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        self.cast(g, "Garden Ornament 0")
        self.assertEqual(g.state.zones[Zone.EXILE], [original])
        first, = self.tokens(g)
        modified = g.state.definition(first)
        self.assertEqual(modified.name, g.state.definition(original).name)
        self.assertEqual(modified.mana_cost, g.state.definition(original).mana_cost)
        self.assertEqual(set(modified.types), {"Creature", "Enchantment"})
        self.assertEqual(set(modified.colors), {"B"})
        self.assertEqual(set(modified.subtypes), {"Shrine", "Zombie"})
        self.assertEqual(str(modified.power), "3")
        self.assertEqual(str(modified.toughness), "3")
        self.assertEqual(g.behavior(first).token_multiplier, 2)
        g.state.permanents[first].tapped = True
        # Populate through authored handler; no spell needed to test copy semantics.
        g._populate(self.card(g, "Garden Ornament 2", Zone.BATTLEFIELD))
        g.resolve_stack()
        tokens = self.tokens(g)
        self.assertEqual(len(tokens), 3)
        self.assertTrue(all(g.state.definition(t) == modified for t in tokens))
        self.assertTrue(g.state.permanents[first].tapped)
        self.assertTrue(all(not g.state.permanents[t].tapped for t in tokens if t != first))
        self.assertEqual(g.state.zones[Zone.EXILE], [original])
        self.assertEqual(g.state.spells_cast, 1)

    def test_modified_copy_of_eligible_enchantment_creature_replaces_base_values(self):
        g = self.game(
            ("Observatory 0", "Archivist 0"),
            {
                "Observatory 0": {"draw_on_enter_type": None, "triggers": (
                    TriggerSpec("enter", "exile_enchantment_copy", "Artifact", optional=True),
                )},
                "Archivist 0": {"copyable": True},
            },
            {"Archivist 0": {"colors": ("G", "W"), "subtypes": ("Nymph",),
                             "power": "1", "toughness": "4"}},
        )
        observer = self.put(g, "Observatory 0")
        original = self.move(g, "Archivist 0", Zone.GRAVEYARD)
        g.create_tokens(TokenSpec("Test Relic", ("Artifact",)), 1, observer)
        g.resolve_stack()
        self.assertEqual(g.state.zones[Zone.EXILE], [original])
        copied, = [t for t in self.tokens(g) if g.state.definition(t).name == "Archivist 0"]
        derived = g.state.definition(copied)
        self.assertEqual(derived.types, g.state.definition(original).types)
        self.assertEqual(derived.colors, ("B",))
        self.assertEqual(set(derived.subtypes), {"Nymph", "Zombie"})
        self.assertEqual((derived.power, derived.toughness), ("3", "3"))
        self.assertEqual(g.behavior(copied).draw_on_cast_type, "Enchantment")
        self.assertEqual(g.state.definition(original).colors, ("G", "W"))
        self.assertEqual((g.state.definition(original).power, g.state.definition(original).toughness),
                         ("1", "4"))
        self.assertIsNone(g.state.outcome)

    def test_modified_doubler_chain_creates_2048_copies_of_second_graveyard_card(self):
        g = self.game(
            ("Garden Ornament 0", "Garden Ornament 1", "Garden Ornament 2",
             "Garden Ornament 3", "Garden Ornament 4", "Ivory Meadow", "Workshop Grove"),
            {
                "Garden Ornament 0": {"triggers": (TriggerSpec("self_enter", "exile_enchantment_copy"),)},
                "Garden Ornament 1": {"copyable": True, "token_multiplier": 2},
                "Garden Ornament 2": {"triggers": (TriggerSpec("cast", "populate", "Enchantment"),)},
                "Garden Ornament 3": {"triggers": (TriggerSpec("self_enter", "exile_enchantment_copy"),)},
                "Garden Ornament 4": {"copyable": True},
            },
        )
        first = self.move(g, "Garden Ornament 1", Zone.GRAVEYARD)
        second = self.move(g, "Garden Ornament 4", Zone.GRAVEYARD)
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        self.cast(g, "Garden Ornament 0")
        self.assertEqual(len(self.tokens(g)), 1)
        source = self.put(g, "Garden Ornament 2")
        g._populate(source)
        g.resolve_stack()
        self.assertEqual(len(self.tokens(g)), 3)
        g._populate(source)
        g.resolve_stack()
        self.assertEqual(len(self.tokens(g)), 11)
        # A second recursion effect selects the only remaining eligible card.
        recursion = self.card(g, "Garden Ornament 3")
        g.move_card(recursion, Zone.HAND, Zone.BATTLEFIELD)
        g.resolve_stack()
        copies = [i for i in self.tokens(g) if g.state.definition(i).name == "Garden Ornament 4"]
        self.assertEqual(len(copies), 2048)
        self.assertEqual(len(self.tokens(g)), 2059)
        self.assertEqual(g.state.zones[Zone.EXILE], [first, second])
        self.assertTrue(all(g.state.definition(i).colors == ("B",) for i in copies))
        self.assertIsNone(g.state.outcome)
        g.state.assert_invariants()

    def test_optional_graveyard_copy_decline_does_not_exile(self):
        class Decline(DevelopmentPilot):
            def accept_trigger(self, game, item):
                return False

        g = self.game(
            ("Garden Ornament 0", "Garden Ornament 1", "Ivory Meadow", "Workshop Grove"),
            {
                "Garden Ornament 0": {"triggers": (
                    TriggerSpec("self_enter", "exile_enchantment_copy", optional=True),
                )},
                "Garden Ornament 1": {"copyable": True},
            },
        )
        original = self.move(g, "Garden Ornament 1", Zone.GRAVEYARD)
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        self.cast(g, "Garden Ornament 0", Decline())
        self.assertIn(original, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(self.tokens(g), [])

    def test_graveyard_copy_does_not_target_creature_token_or_aura(self):
        class CaptureChoices(DevelopmentPilot):
            def __init__(self):
                self.candidates = None

            def choose_graveyard_target(self, game, item, candidates):
                self.candidates = tuple(candidates)
                return candidates[0] if candidates else None

        g = self.game(
            ("Observatory 0", "Garden Ornament 0", "Garden Ornament 1", "Workshop Apprentice 0"),
            {
                "Observatory 0": {"draw_on_enter_type": None, "triggers": (
                    TriggerSpec("enter", "exile_enchantment_copy", "Artifact", optional=True),
                )},
                "Garden Ornament 1": {"copyable": True},
            },
            {"Garden Ornament 0": {"subtypes": ("Aura",)}},
        )
        source = self.put(g, "Observatory 0")
        self.move(g, "Garden Ornament 0", Zone.GRAVEYARD)
        eligible = self.move(g, "Garden Ornament 1", Zone.GRAVEYARD)
        self.move(g, "Workshop Apprentice 0", Zone.GRAVEYARD)
        token = g.create_tokens(SPIRIT, 1, source)[0]
        g.state.move(token, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        pilot = CaptureChoices()
        g._pilot = pilot
        g.create_tokens(TokenSpec("Test Relic", ("Artifact",)), 1, source)
        self.assertEqual(pilot.candidates, (eligible,))
        self.assertEqual(g.stack[-1].target_id, eligible)
        g.resolve_stack()
        self.assertIn(eligible, g.state.zones[Zone.EXILE])
        self.assertNotIn(token, g.state.zones[Zone.GRAVEYARD])

    def test_up_to_one_can_be_zero_even_if_target_available(self):
        class NoTarget(DevelopmentPilot):
            def choose_graveyard_target(self, game, item, candidates):
                return None

        g = self.game(
            ("Garden Ornament 0", "Garden Ornament 1", "Ivory Meadow", "Workshop Grove"),
            {
                "Garden Ornament 0": {"triggers": (
                    TriggerSpec("self_enter", "exile_enchantment_copy"),
                )},
                "Garden Ornament 1": {"copyable": True},
            },
        )
        eligible = self.move(g, "Garden Ornament 1", Zone.GRAVEYARD)
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        self.cast(g, "Garden Ornament 0", NoTarget())
        self.assertIn(eligible, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(self.tokens(g), [])
        self.assertIsNone(g.state.outcome)

    def test_draw_failure_waits_until_compound_finishes(self):
        g = self.game(
            ("Archivist 0",),
            {"Archivist 0": {"draw_on_cast_type": None, "triggers": (
                TriggerSpec("enter", "draw", "Artifact", then=(EffectSpec("gain_life", 2),)),
            )}},
        )
        source = self.put(g, "Archivist 0")
        # Controlled empty-library state, with all physical cards conserved.
        for card_id in tuple(g.state.zones[Zone.LIBRARY]):
            g.state.move(card_id, Zone.LIBRARY, Zone.GRAVEYARD)
        g.create_tokens(TokenSpec("Test Relic", ("Artifact",)), 1, source)
        g.resolve_stack()
        self.assertEqual(g.state.life, 42)
        self.assertEqual(g.state.outcome, "deck_out")
        failed = next(e for e in g.events if e["kind"] == "draw_failed")
        gain = next(e for e in g.events if e["kind"] == "gain_life")
        loss = next(e for e in g.events if e["kind"] == "deck_out")
        self.assertLess(failed["sequence"], gain["sequence"])
        self.assertLess(gain["sequence"], loss["sequence"])

    def test_unsupported_graveyard_copy_stops_before_exile(self):
        g = self.game(
            ("Observatory 0", "Garden Ornament 0"),
            {"Observatory 0": {"draw_on_enter_type": None, "triggers": (
                TriggerSpec("enter", "exile_enchantment_copy", "Artifact", optional=True),
            )}},
        )
        observer = self.put(g, "Observatory 0")
        original = self.move(g, "Garden Ornament 0", Zone.GRAVEYARD)
        g.create_tokens(TokenSpec("Test Relic", ("Artifact",)), 1, observer)
        g.resolve_stack()
        self.assertEqual(g.state.outcome, "review_required")
        self.assertIn(original, g.state.zones[Zone.GRAVEYARD])
        self.assertNotIn(original, g.state.zones[Zone.EXILE])
        self.assertEqual(len(self.tokens(g)), 1)

    def test_departed_copy_subject_requires_review_instead_of_silent_noop(self):
        g = self.game(
            ("Observatory 0",),
            {"Observatory 0": {"draw_on_enter_type": None, "triggers": (
                TriggerSpec("enter", "copy_subject", "Enchantment",
                            optional=True, once_each_turn=True),
            )}},
        )
        observer = self.put(g, "Observatory 0")
        subject = g.create_tokens(SPIRIT, 1, observer)[0]
        g.move_card(subject, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        self.assertIn(subject, g.state.ceased_tokens)
        self.assertEqual(g.state.zones[Zone.GRAVEYARD], [])
        g.resolve_stack()
        self.assertEqual(g.state.outcome, "review_required")
        self.assertEqual(self.tokens(g), [])

    def test_ondulike_once_per_turn_marks_acceptance_not_trigger_count(self):
        class DeclineFirst(DevelopmentPilot):
            def __init__(self):
                self.calls = 0

            def accept_trigger(self, game, item):
                self.calls += 1
                return self.calls > 1

        g = self.game(
            ("Observatory 0",),
            {"Observatory 0": {"draw_on_enter_type": None, "triggers": (
                TriggerSpec("enter", "copy_subject", "Enchantment",
                            optional=True, once_each_turn=True),
            )}},
        )
        observer = self.put(g, "Observatory 0")
        pilot = DeclineFirst()
        g._pilot = pilot
        g.create_tokens(SPIRIT, 3, observer)
        self.assertEqual(len(g.stack), 3)
        g.resolve_stack()
        self.assertEqual(len(self.tokens(g)), 4)
        self.assertEqual(pilot.calls, 2)
        g.create_tokens(SPIRIT, 1, observer)
        self.assertEqual(g.stack, [])
        self.assertEqual(len(self.tokens(g)), 5)
        # New incarnation of the observer in the same turn permits its own action.
        g.state.move(observer, Zone.BATTLEFIELD, Zone.HAND)
        g.state.move(observer, Zone.HAND, Zone.BATTLEFIELD)
        g.create_tokens(SPIRIT, 1, observer)
        g.resolve_stack()
        self.assertEqual(len(self.tokens(g)), 7)
        # A new turn resets the limit again.
        g.state.turn += 1
        g.create_tokens(SPIRIT, 1, observer)
        g.resolve_stack()
        self.assertEqual(len(self.tokens(g)), 9)


if __name__ == "__main__":
    unittest.main()
