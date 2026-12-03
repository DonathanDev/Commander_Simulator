from dataclasses import replace
import unittest
from commander_simulator.behaviors import Behavior, TokenSpec, TriggerSpec
from commander_simulator.demo import fixture
from commander_simulator.engine import Game
from commander_simulator.game_state import Zone, Phase
from commander_simulator.pilot import DevelopmentPilot

SPIRIT = TokenSpec("Test Spirit", ("Creature", "Enchantment"), ("W",), 2, 2, ("Spirit",))
TREASURE_LIKE = TokenSpec("Test Ornament", ("Artifact",))

class TriggerTokenTests(unittest.TestCase):
    def game(self, initial, changes=None, **kwargs):
        deck, catalog, behaviors = fixture()
        for name, attrs in (changes or {}).items():
            key = catalog.resolve(name).card_id
            behaviors[key] = replace(behaviors[key], **attrs)
        rest = list(deck.main)
        for name in initial:
            rest.remove(name)
        g = Game(deck, catalog, behaviors, 42, fixed_order=tuple(initial) + tuple(rest), **kwargs)
        g.state.turn = 3
        g.enter_phase(Phase.MAIN1)
        return g

    def put(self, g, name):
        i = next(i for i in g.state.zones[Zone.HAND] if g.state.definition(i).name == name)
        g.state.move(i, Zone.HAND, Zone.BATTLEFIELD)
        return i

    def cast(self, g, name, pilot=None):
        action = next(a for a in g.legal_actions() if g.state.definition(a.instance_id).name == name)
        g.execute(action, pilot=pilot)
        return action.instance_id

    def tokens(self, g):
        return [i for i in g.state.zones[Zone.BATTLEFIELD] if g.state.cards[i].is_token]

    def test_spell_and_trigger_stack_order(self):
        g = self.game(("Archivist 0", "Observatory 0", "Ivory Meadow", "Workshop Grove",
                       "Garden Ornament 0"))
        cast_observer = self.put(g, "Archivist 0")
        enter_observer = self.put(g, "Observatory 0")
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        spell = self.cast(g, "Garden Ornament 0")
        ordered = [(e["stack_kind"], e["source_id"]) for e in g.events if e["kind"] == "stack_resolve"]
        self.assertEqual(ordered, [("trigger", cast_observer), ("spell", spell), ("trigger", enter_observer)])
        self.assertEqual(g.stack, [])

    def test_token_batch_enters_without_casting(self):
        g = self.game(("Archivist 0", "Observatory 0"))
        self.put(g, "Archivist 0")
        source = self.put(g, "Observatory 0")
        tokens = g.create_tokens(SPIRIT, 3, source)
        self.assertEqual(len(tokens), 3)
        self.assertEqual(g.state.extra_draws, 0)
        self.assertEqual(len(g.stack), 3)
        self.assertEqual(g.legal_actions(), ())
        g.resolve_stack()
        self.assertEqual(g.state.extra_draws, 3)
        self.assertEqual(g.state.spells_cast, 0)
        self.assertEqual(len(g.state.cards), 103)
        self.assertTrue(all(g.state.permanents[i].entered_turn == 3 for i in tokens))

    def test_batch_observers_see_each_other_and_self(self):
        g = self.game(("Observatory 0",), {"Observatory 0": {"copyable": True}})
        source = self.put(g, "Observatory 0")
        ids = g.create_copies(source, 2, source)
        # 3 enchantment observers x 2 entering enchantments.
        self.assertEqual(len(g.stack), 6)
        self.assertEqual(set(i.source_id for i in g.stack), {source, *ids})
        g.resolve_stack()
        self.assertEqual(g.state.extra_draws, 6)

    def test_self_enter_draw_is_one_trigger_with_two_draws(self):
        g = self.game(("Garden Ornament 0", "Ivory Meadow", "Workshop Grove"),
                      {"Garden Ornament 0": {"draw_on_self_enter": 2}})
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        self.cast(g, "Garden Ornament 0")
        self.assertEqual(g.state.extra_draws, 2)
        self.assertEqual(sum(e["kind"] == "trigger" for e in g.events), 1)

    def test_replacements_not_triggers(self):
        g = self.game(("Garden Ornament 0", "Garden Ornament 1"),
                      {n: {"token_multiplier": 2} for n in ("Garden Ornament 0", "Garden Ornament 1")})
        source = self.put(g, "Garden Ornament 0")
        self.put(g, "Garden Ornament 1")
        ids = g.create_tokens(SPIRIT, 2, source)
        self.assertEqual(len(ids), 8)
        self.assertEqual(len(g.stack), 0)
        self.assertEqual([(e["before"], e["after"]) for e in g.events if e["kind"] == "replacement"],
                         [(2, 4), (4, 8)])
        self.assertFalse(any(e["kind"] == "trigger" for e in g.events))

    def test_new_doublers_only_affect_future_creation(self):
        g = self.game(("Archivist 0", "Garden Ornament 0", "Garden Ornament 1",
                       "Ivory Meadow", "Workshop Grove"),
                      {"Archivist 0": {"copyable": True, "token_multiplier": 2, "draw_on_cast_type": None},
                       "Garden Ornament 0": {"triggers": (TriggerSpec("cast", "populate", "Enchantment"),)}})
        source = self.put(g, "Archivist 0")
        self.put(g, "Garden Ornament 0")
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        copies = g.create_copies(source, 1, source)
        self.assertEqual(len(copies), 2)
        self.cast(g, "Garden Ornament 1", DevelopmentPilot())
        self.assertEqual(len(self.tokens(g)), 10)
        # 11 existing doublers, each applied once: 2**11 = 2048.
        final = g.create_tokens(SPIRIT, 1, source)
        self.assertEqual(len(final), 2048)
        self.assertEqual(len(self.tokens(g)), 2058)
        self.assertEqual(g.stack, [])
        g.state.assert_invariants()

    def test_populate_copies_characteristics_not_tapped_state(self):
        g = self.game(("Garden Ornament 0", "Garden Ornament 1", "Ivory Meadow", "Workshop Grove"),
                      {"Garden Ornament 0": {"triggers": (TriggerSpec("cast", "populate", "Enchantment"),)}})
        source = self.put(g, "Garden Ornament 0")
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        artifact = g.create_tokens(TREASURE_LIKE, 1, source)[0]
        original = g.create_tokens(SPIRIT, 1, source)[0]
        g.state.permanents[original].tapped = True
        self.cast(g, "Garden Ornament 1")
        copy = self.tokens(g)[-1]
        self.assertNotEqual(copy, original)
        self.assertEqual(g.state.cards[copy].token_spec, SPIRIT)
        self.assertEqual(g.state.definition(copy), g.state.definition(original))
        self.assertFalse(g.state.permanents[copy].tapped)
        self.assertTrue(g.state.permanents[original].tapped)
        self.assertEqual([e["chosen_id"] for e in g.events if e["kind"] == "populate"], [original])
        self.assertNotEqual(copy, artifact)

    def test_populate_without_creature_is_noop(self):
        g = self.game(("Garden Ornament 0", "Garden Ornament 1", "Ivory Meadow", "Workshop Grove"),
                      {"Garden Ornament 0": {"triggers": (TriggerSpec("cast", "populate", "Enchantment"),)}})
        self.put(g, "Garden Ornament 0")
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        self.cast(g, "Garden Ornament 1")
        self.assertEqual(self.tokens(g), [])
        self.assertIsNone(next(e for e in g.events if e["kind"] == "populate")["chosen_id"])

    def test_trigger_order_changes_outcome(self):
        class PopulateFirst(DevelopmentPilot):
            def order_triggers(self, game, pending):
                return tuple(i.item_id for i in sorted(pending, key=lambda i: i.effect.effect == "populate"))

        def run(pilot):
            g = self.game(("Garden Ornament 0", "Garden Ornament 1", "Ivory Meadow", "Workshop Grove"),
                          {"Garden Ornament 0": {"triggers": (
                              TriggerSpec("cast", "create_token", "Enchantment", token=SPIRIT),
                              TriggerSpec("cast", "populate", "Enchantment"))}})
            self.put(g, "Garden Ornament 0")
            self.put(g, "Ivory Meadow")
            self.put(g, "Workshop Grove")
            self.cast(g, "Garden Ornament 1", pilot)
            return len(self.tokens(g))
        self.assertEqual(run(DevelopmentPilot()), 2)
        self.assertEqual(run(PopulateFirst()), 1)

    def test_nested_enter_trigger_resolves_before_lower_stack_items(self):
        g = self.game(("Garden Ornament 0", "Garden Ornament 1", "Ivory Meadow", "Workshop Grove",
                       "Observatory 0"),
                      {"Garden Ornament 0": {"triggers": (
                          TriggerSpec("cast", "gain_life", "Enchantment", amount=2),
                          TriggerSpec("cast", "create_token", "Enchantment", token=SPIRIT))}})
        self.put(g, "Garden Ornament 0")
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        self.put(g, "Observatory 0")
        self.cast(g, "Garden Ornament 1", DevelopmentPilot())
        sequence = [e["kind"] for e in g.events]
        self.assertLess(sequence.index("create_tokens"), sequence.index("draw"))
        self.assertLess(sequence.index("draw"), sequence.index("gain_life"))
        self.assertEqual(g.state.life, 42)
        self.assertEqual(g.state.extra_draws, 2)

    def test_no_partial_creation_when_cap_exceeded(self):
        g = self.game(("Garden Ornament 0",), {"Garden Ornament 0": {"token_multiplier": 2}}, token_limit=3)
        source = self.put(g, "Garden Ornament 0")
        self.assertEqual(g.create_tokens(SPIRIT, 2, source), ())
        self.assertEqual(g.state.outcome, "token_cap")
        self.assertEqual(len(g.state.cards), 100)
        self.assertEqual(g.legal_actions(), ())

    def test_trigger_discovery_cap(self):
        g = self.game(("Observatory 0",), stack_limit=2)
        source = self.put(g, "Observatory 0")
        g.create_tokens(SPIRIT, 3, source)
        self.assertEqual(g.state.outcome, "stack_cap")
        self.assertEqual(g.state.extra_draws, 0)
        self.assertEqual(len(self.tokens(g)), 3)
        self.assertEqual(g.legal_actions(), ())

    def test_trigger_resolution_cap_for_recursive_chain(self):
        g = self.game(("Garden Ornament 0",),
                      {"Garden Ornament 0": {"triggers": (TriggerSpec("enter", "create_token",
                                                                    "Creature", token=SPIRIT),)}},
                      stack_limit=3)
        source = self.put(g, "Garden Ornament 0")
        g.create_tokens(SPIRIT, 1, source)
        g.resolve_stack()
        self.assertEqual(g.state.outcome, "stack_cap")
        self.assertEqual(len(self.tokens(g)), 4)
        self.assertEqual(len(g.stack), 1)
        self.assertEqual(g.events[-1]["stage"], "resolution")

    def test_unverified_copy_requests_review(self):
        g = self.game(("Garden Ornament 0",))
        source = self.put(g, "Garden Ornament 0")
        self.assertEqual(g.create_copies(source, 1, source), ())
        self.assertEqual(g.state.outcome, "review_required")
        self.assertEqual(self.tokens(g), [])

    def test_token_zone_movement_ceases_at_boundary(self):
        g = self.game(("Garden Ornament 0",))
        source = self.put(g, "Garden Ornament 0")
        i = g.create_tokens(SPIRIT, 1, source)[0]
        g.move_card(i, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        self.assertIn(i, g.state.ceased_tokens)
        self.assertNotIn(i, g.state.zones[Zone.GRAVEYARD])
        g.state.assert_invariants()

    def test_other_and_nontoken_filters(self):
        g = self.game(("Observatory 0", "Garden Ornament 0", "Ivory Meadow", "Workshop Grove"),
                      {"Observatory 0": {"copyable": True, "draw_on_enter_type": None,
                                         "triggers": (TriggerSpec("enter", "draw", "Enchantment",
                                                                  other_only=True, nontoken_only=True),)}})
        source = self.put(g, "Observatory 0")
        g.create_copies(source, 2, source)
        self.assertEqual(g.stack, [])
        self.put(g, "Ivory Meadow")
        self.put(g, "Workshop Grove")
        self.cast(g, "Garden Ornament 0")
        self.assertEqual(g.state.extra_draws, 3)

    def test_review_event_retains_state_and_stack_context(self):
        g = self.game(("Garden Ornament 0", "Observatory 0"))
        source = self.put(g, "Garden Ornament 0")
        self.put(g, "Observatory 0")
        g.create_tokens(SPIRIT, 1, source)
        expected = g.stack[0].item_id
        g.create_copies(source, 1, source)
        event = g.events[-1]
        self.assertEqual(event["kind"], "review_required")
        self.assertEqual(event["context"]["pending_stack"][0]["item_id"], expected)
        self.assertEqual(len(event["context"]["permanents"]), 3)
        self.assertEqual(event["context"]["state"]["tokens"], 1)

    def test_seeded_token_runs_are_reproducible(self):
        deck, catalog, behaviors = fixture()
        for name in (f"Garden Ornament {i}" for i in range(18)):
            key = catalog.resolve(name).card_id
            behaviors[key] = replace(behaviors[key], triggers=(TriggerSpec("self_enter", "create_token", token=SPIRIT),))
        a = Game(deck, catalog, behaviors, 42).run(DevelopmentPilot())
        b = Game(deck, catalog, behaviors, 42).run(DevelopmentPilot())
        self.assertEqual(a, b)
        self.assertEqual(a["outcome"], "horizon")
        self.assertGreater(a["snapshots"][-1]["tokens"], 0)
        self.assertEqual(a["schema_version"], 16)
        self.assertEqual(a["checkpoint"], "M1-paid-mana")
        self.assertEqual(a["pilot"], "development-v13")
        self.assertEqual(a["pending_stack"], [])

    def test_invalid_behavior_definitions(self):
        for constructor in (
            lambda: Behavior(token_multiplier=0),
            lambda: TriggerSpec("enter", "populate", amount=2),
            lambda: TriggerSpec("cast", "create_token"),
            lambda: TokenSpec("Invalid", ("Creature",)),
        ):
            with self.assertRaises(ValueError):
                constructor()

if __name__ == "__main__":
    unittest.main()
