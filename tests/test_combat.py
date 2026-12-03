"""Bounded, unblocked combat and state-based action regression tests."""
from dataclasses import replace
import unittest

from commander_simulator.behaviors import EffectSpec, TokenSpec, TriggerSpec
from commander_simulator.cards import CardCatalog
from commander_simulator.characteristics import AnthemSpec
from commander_simulator.demo import fixture
from commander_simulator.engine import Game
from commander_simulator.game_state import Phase, Zone
from commander_simulator.pilot import DevelopmentPilot


SPIRIT = TokenSpec("Test Spirit", ("Creature",), ("W",), 2, 2, ("Spirit",))


class CombatTests(unittest.TestCase):
    def game(self, initial=(), changes=None, metadata=None, duplicate=None, *, combat=True, fresh=False):
        deck, catalog, behaviors = fixture()
        if duplicate:
            deck = replace(deck, main=(duplicate,) + deck.main[1:])
        for name, attrs in (changes or {}).items():
            key = catalog.resolve(name).card_id
            behaviors[key] = replace(behaviors[key], **attrs)
        definitions = []
        for name in dict.fromkeys(deck.main + deck.commanders):
            definition = catalog.resolve(name)
            if "Creature" in definition.types:
                definition = replace(definition, power="2", toughness="2")
            definitions.append(replace(definition, **(metadata or {}).get(name, {})))
        catalog = CardCatalog(tuple(definitions))
        rest = list(deck.main)
        for name in initial:
            rest.remove(name)
        g = Game(deck, catalog, behaviors, 42, combat=combat,
                 fixed_order=tuple(initial) + tuple(rest))
        if not fresh:
            g.state.turn = 2
            g.enter_phase(Phase.MAIN1)
        return g

    def card(self, g, name, zone=Zone.HAND):
        return next(i for i in g.state.zones[zone] if g.state.definition(i).name == name)

    def put(self, g, name, source=Zone.HAND):
        instance = self.card(g, name, source)
        g.state.move(instance, source, Zone.BATTLEFIELD)
        return instance

    def begin_combat(self, g):
        g.enter_phase(Phase.COMBAT)

    def test_attack_eligibility_phase_tap_sickness_haste_and_type(self):
        g = self.game(
            ("Workshop Apprentice 0", "Workshop Apprentice 1", "Workshop Apprentice 2",
             "Workshop Apprentice 3", "Garden Ornament 0"),
            {"Workshop Apprentice 0": {"vigilance": True},
             "Workshop Apprentice 3": {"haste": True}},
        )
        old = self.put(g, "Workshop Apprentice 0")
        tapped = self.put(g, "Workshop Apprentice 1")
        ornament = self.put(g, "Garden Ornament 0")
        g.state.turn += 1
        g.state.permanents[tapped].tapped = True
        sick = self.put(g, "Workshop Apprentice 2")
        haste = self.put(g, "Workshop Apprentice 3")
        self.assertEqual(g.legal_attackers(), ())
        self.begin_combat(g)
        self.assertEqual(set(g.legal_attackers()), {old, haste})
        for invalid in (tapped, sick, ornament):
            with self.assertRaises(ValueError):
                g.combat((invalid,))
        with self.assertRaises(ValueError):
            g.combat((old, old))
        self.assertEqual(g.state.combat_damage, 0)
        g.combat((old, haste))
        self.assertFalse(g.state.permanents[old].tapped)
        self.assertTrue(g.state.permanents[haste].tapped)
        self.assertEqual(g.state.combat_damage, 4)
        self.assertEqual(g.legal_attackers(), ())
        with self.assertRaises(ValueError):
            g.combat((old,))

    def test_combat_damage_lifelink_commander_and_zero_floor(self):
        g = self.game(
            ("Workshop Apprentice 0", "Workshop Apprentice 1", "Workshop Apprentice 2"),
            {"Workshop Apprentice 1": {"lifelink": True, "vigilance": True},
             "Workshop Apprentice 2": {"lifelink": True}},
            {"Expedition Captain": {"power": "4", "toughness": "4"},
             "Workshop Apprentice 1": {"power": "3"},
             "Workshop Apprentice 2": {"power": "-3"}},
        )
        commander = self.put(g, "Expedition Captain", Zone.COMMAND)
        normal = self.put(g, "Workshop Apprentice 0")
        vigilant = self.put(g, "Workshop Apprentice 1")
        negative = self.put(g, "Workshop Apprentice 2")
        g.state.turn += 1
        self.begin_combat(g)
        g.combat((normal, commander, vigilant, negative))
        self.assertEqual(g.state.combat_damage, 9)
        self.assertEqual(g.state.commander_damage, 4)
        self.assertEqual(g.state.turn_combat_damage, 9)
        self.assertEqual(g.state.attacks_declared, 4)
        self.assertEqual(g.state.life, 43)
        self.assertFalse(g.state.permanents[vigilant].tapped)
        self.assertTrue(g.state.permanents[commander].tapped)

    def test_attack_copy_resolves_before_damage_and_haste_token_does_not_join(self):
        g = self.game(
            ("Garden Ornament 0", "Workshop Apprentice 0"),
            {"Expedition Captain": {"triggers": (
                TriggerSpec("self_attack", "exile_enchantment_copy"),
            )},
             "Garden Ornament 0": {"copyable": True, "haste": True,
                                   "anthems": (AnthemSpec(power=2),)}},
            {"Expedition Captain": {"power": "4", "toughness": "4"}},
        )
        commander = self.put(g, "Expedition Captain", Zone.COMMAND)
        original = self.card(g, "Garden Ornament 0")
        g.state.move(original, Zone.HAND, Zone.GRAVEYARD)
        ordinary = self.put(g, "Workshop Apprentice 0")
        g.state.turn += 1
        self.begin_combat(g)
        g.combat((commander, ordinary))
        token, = (i for i in g.state.zones[Zone.BATTLEFIELD] if g.state.cards[i].is_token)
        self.assertIn(original, g.state.zones[Zone.EXILE])
        self.assertEqual(g.state.definition(token).power, "3")
        self.assertFalse(g.state.permanents[token].tapped)
        self.assertEqual(g.state.commander_damage, 6)
        # New token is 5/3 with haste, but was not declared in this attack.
        self.assertEqual(g.state.combat_damage, 6 + 4)
        self.assertEqual(g.legal_attackers(), ())

    def test_attack_trigger_kills_attacker_before_damage(self):
        g = self.game(
            ("Workshop Apprentice 0", "Workshop Apprentice 1"),
            {"Workshop Apprentice 0": {"triggers": (
                TriggerSpec("self_attack", "add_minus_counters", amount=2),
            )}},
        )
        first = self.put(g, "Workshop Apprentice 0")
        second = self.put(g, "Workshop Apprentice 1")
        g.state.turn += 1
        self.begin_combat(g)
        g.combat((first, second))
        self.assertIn(first, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(g.state.attacks_declared, 2)
        self.assertEqual(g.state.combat_damage, 2)

    def test_anthem_keywords_integrate_with_combat_and_mana(self):
        g = self.game(
            ("Garden Ornament 0", "Workshop Apprentice 0"),
            {"Garden Ornament 0": {"anthems": (
                AnthemSpec(keywords=("haste", "vigilance", "lifelink")),
            )}},
        )
        self.put(g, "Garden Ornament 0")
        subject = self.put(g, "Workshop Apprentice 0")
        self.assertIn(subject, {s.source_id for s in g.sources()})
        self.begin_combat(g)
        self.assertIn(subject, g.legal_attackers())
        g.combat((subject,))
        self.assertFalse(g.state.permanents[subject].tapped)
        self.assertEqual(g.state.combat_damage, 2)
        self.assertEqual(g.state.life, 42)

    def test_unknown_creature_power_requests_review_before_attacking(self):
        g = self.game(
            ("Workshop Apprentice 0",),
            metadata={"Workshop Apprentice 0": {"power": "*"}},
        )
        subject = self.put(g, "Workshop Apprentice 0")
        g.state.turn += 1
        self.begin_combat(g)
        g.combat((subject,))
        self.assertEqual(g.state.outcome, "review_required")
        self.assertFalse(g.state.permanents[subject].tapped)
        self.assertEqual(g.state.attacks_declared, 0)
        self.assertEqual(g.state.combat_damage, 0)
        self.assertTrue(any(event["kind"] == "review_required" for event in g.events))

    def test_unknown_creature_toughness_requests_review_at_boundary(self):
        g = self.game(
            ("Workshop Apprentice 0",),
            metadata={"Workshop Apprentice 0": {"toughness": "*"}},
        )
        subject = self.put(g, "Workshop Apprentice 0")
        g.resolve_stack()
        self.assertEqual(g.state.outcome, "review_required")
        self.assertIn(subject, g.state.zones[Zone.BATTLEFIELD])

    def test_attack_triggers_have_separate_subjects_and_other_only(self):
        g = self.game(
            ("Workshop Apprentice 0", "Workshop Apprentice 1", "Workshop Apprentice 2"),
            {"Workshop Apprentice 0": {"triggers": (
                TriggerSpec("attack", "gain_life", "Creature", other_only=True),
                TriggerSpec("self_attack", "gain_life", amount=3),
            )}},
        )
        first = self.put(g, "Workshop Apprentice 0")
        second = self.put(g, "Workshop Apprentice 1")
        third = self.put(g, "Workshop Apprentice 2")
        g.state.turn += 1
        self.begin_combat(g)
        g.combat((first, second, third))
        self.assertEqual(g.state.life, 45)

    def test_double_counters_cancel_and_damage_does_not_change_toughness(self):
        g = self.game(
            ("Garden Ornament 0", "Workshop Apprentice 0"),
            {"Garden Ornament 0": {"counter_multiplier": 2}},
        )
        doubler = self.put(g, "Garden Ornament 0")
        subject = self.put(g, "Workshop Apprentice 0")
        g.add_counters(subject, plus=2)
        g.resolve_stack()
        self.assertEqual(g.state.permanents[subject].plus_counters, 4)
        g.add_counters(subject, minus=1)
        g.resolve_stack()
        self.assertEqual(g.state.permanents[subject].plus_counters, 2)
        self.assertEqual(g.state.permanents[subject].minus_counters, 0)
        g.move_card(doubler, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.add_counters(subject, plus=1)
        g.resolve_stack()
        self.assertEqual(g.state.permanents[subject].plus_counters, 3)
        g.mark_damage(subject, 4)
        self.assertIn(subject, g.state.zones[Zone.BATTLEFIELD])
        self.assertEqual(g.state.permanents[subject].damage, 4)
        g.mark_damage(subject, 1)
        g.resolve_stack()
        self.assertIn(subject, g.state.zones[Zone.GRAVEYARD])

    def test_triggered_counter_effect_applies_to_its_source(self):
        g = self.game(
            ("Workshop Apprentice 0", "Workshop Apprentice 1", "Garden Ornament 0"),
            {"Workshop Apprentice 0": {"triggers": (
                TriggerSpec("attack", "add_plus_counters", "Creature", other_only=True,
                            then=(EffectSpec("draw"),)),
            )},
             "Garden Ornament 0": {"counter_multiplier": 2}},
        )
        growing = self.put(g, "Workshop Apprentice 0")
        other = self.put(g, "Workshop Apprentice 1")
        self.put(g, "Garden Ornament 0")
        g.state.turn += 1
        self.begin_combat(g)
        g.combat((growing, other))
        self.assertEqual(g.state.permanents[growing].plus_counters, 2)
        self.assertEqual(g.state.permanents[other].plus_counters, 0)
        self.assertEqual(g.state.extra_draws, 1)
        self.assertEqual(g.state.combat_damage, 6)

    def test_indestructible_prevents_lethal_damage_but_not_zero_toughness(self):
        g = self.game(
            ("Workshop Apprentice 0", "Workshop Apprentice 1"),
            {"Workshop Apprentice 0": {"indestructible": True}},
        )
        durable = self.put(g, "Workshop Apprentice 0")
        ordinary = self.put(g, "Workshop Apprentice 1")
        g.mark_damage(durable, 9)
        g.mark_damage(ordinary, 2)
        g.resolve_stack()
        self.assertIn(ordinary, g.state.zones[Zone.GRAVEYARD])
        self.assertIn(durable, g.state.zones[Zone.BATTLEFIELD])
        self.assertEqual(g.state.permanents[durable].damage, 9)
        g.add_counters(durable, minus=2)
        g.resolve_stack()
        self.assertIn(durable, g.state.zones[Zone.GRAVEYARD])

    def test_sba_reaches_fixed_point_after_anthem_is_lost(self):
        g = self.game(
            ("Workshop Apprentice 0", "Workshop Apprentice 1"),
            {"Workshop Apprentice 0": {"anthems": (AnthemSpec(toughness=1, other_only=True),)}},
            {"Workshop Apprentice 1": {"toughness": "1"}},
        )
        anthem = self.put(g, "Workshop Apprentice 0")
        follower = self.put(g, "Workshop Apprentice 1")
        g.mark_damage(follower, 1)
        self.assertIn(follower, g.state.zones[Zone.BATTLEFIELD])
        # The anthem does not boost itself. Its death leaves follower lethal.
        g.mark_damage(anthem, 2)
        g.resolve_stack()
        self.assertIn(anthem, g.state.zones[Zone.GRAVEYARD])
        self.assertIn(follower, g.state.zones[Zone.GRAVEYARD])

    def test_simultaneous_deaths_use_pre_event_observers_and_own_triggers(self):
        g = self.game(
            ("Workshop Apprentice 0", "Workshop Apprentice 1"),
            {name: {"triggers": (
                TriggerSpec("dies", "gain_life", "Creature", other_only=True),
                TriggerSpec("self_dies", "gain_life", amount=2),
            )} for name in ("Workshop Apprentice 0", "Workshop Apprentice 1")},
        )
        a = self.put(g, "Workshop Apprentice 0")
        b = self.put(g, "Workshop Apprentice 1")
        # Mark both before the next SBA boundary to model a simultaneous event.
        g.state.permanents[a].damage = 2
        g.state.permanents[b].damage = 2
        g.resolve_stack()
        self.assertIn(a, g.state.zones[Zone.GRAVEYARD])
        self.assertIn(b, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(g.state.life, 46)

    def test_token_death_seen_before_token_ceases(self):
        g = self.game(
            ("Workshop Apprentice 0",),
            {"Workshop Apprentice 0": {"triggers": (
                TriggerSpec("dies", "gain_life", "Creature", other_only=True),
            )}},
        )
        observer = self.put(g, "Workshop Apprentice 0")
        g.create_tokens(SPIRIT, 1, observer)
        token, = (i for i in g.state.zones[Zone.BATTLEFIELD] if g.state.cards[i].is_token)
        g.mark_damage(token, 2)
        g.resolve_stack()
        self.assertEqual(g.state.life, 41)
        self.assertIn(token, g.state.ceased_tokens)
        self.assertNotIn(token, g.state.zones[Zone.GRAVEYARD])
        g.state.assert_invariants()

    def test_legend_rule_leaves_chosen_instance_and_death_trigger_fires(self):
        class KeepLast(DevelopmentPilot):
            def choose_legend(self, game, candidates):
                return candidates[-1]

        g = self.game(
            ("Workshop Apprentice 0", "Workshop Apprentice 0"),
            {"Workshop Apprentice 0": {"triggers": (
                TriggerSpec("self_dies", "gain_life"),
            )}},
            {"Workshop Apprentice 0": {"supertypes": ("Legendary",)}},
            duplicate="Workshop Apprentice 0",
        )
        g._pilot = KeepLast()
        first = self.put(g, "Workshop Apprentice 0")
        second = self.put(g, "Workshop Apprentice 0")
        g.resolve_stack()
        self.assertIn(first, g.state.zones[Zone.GRAVEYARD])
        self.assertIn(second, g.state.zones[Zone.BATTLEFIELD])
        self.assertEqual(g.state.life, 41)

    def test_commander_can_die_and_return_to_command_zone(self):
        g = self.game(
            changes={"Expedition Captain": {"triggers": (
                TriggerSpec("self_dies", "gain_life"),
            )}},
        )
        commander = self.put(g, "Expedition Captain", Zone.COMMAND)
        g.mark_damage(commander, 2)
        g.resolve_stack()
        self.assertIn(commander, g.state.zones[Zone.COMMAND])
        self.assertNotIn(commander, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(g.state.life, 41)
        self.put(g, "Expedition Captain", Zone.COMMAND)
        g.move_card(commander, Zone.BATTLEFIELD, Zone.EXILE)
        g.resolve_stack()
        self.assertIn(commander, g.state.zones[Zone.COMMAND])
        self.assertEqual(g.state.life, 41, "Exile is not a death")

    def test_commander_may_remain_in_graveyard_without_repeated_offer(self):
        class Decline(DevelopmentPilot):
            def __init__(self):
                self.offers = []

            def choose_commander_zone(self, game, destination):
                self.offers.append(destination)
                return False

        g = self.game()
        pilot = Decline()
        g._pilot = pilot
        commander = self.put(g, "Expedition Captain", Zone.COMMAND)
        g.mark_damage(commander, 2)
        g.resolve_stack()
        g.resolve_stack()
        self.assertIn(commander, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(pilot.offers, [Zone.GRAVEYARD])

    def test_unsupported_commander_move_requests_review_without_changing_zone(self):
        g = self.game()
        commander = self.put(g, "Expedition Captain", Zone.COMMAND)
        g.move_card(commander, Zone.BATTLEFIELD, Zone.HAND)
        self.assertEqual(g.state.outcome, "review_required")
        self.assertIn(commander, g.state.zones[Zone.BATTLEFIELD])
        self.assertNotIn(commander, g.state.zones[Zone.HAND])

    def test_opt_in_combat_run_is_deterministic(self):
        first = self.game(("Workshop Apprentice 0", "Ivory Meadow", "Workshop Grove"), fresh=True)
        second = self.game(("Workshop Apprentice 0", "Ivory Meadow", "Workshop Grove"), fresh=True)
        a = first.run(DevelopmentPilot(), turns=8)
        b = second.run(DevelopmentPilot(), turns=8)
        self.assertEqual(a, b)
        self.assertGreater(first.state.combat_damage, 0)
        self.assertLessEqual(first.state.commander_damage, first.state.combat_damage)
        self.assertGreater(first.state.attacks_declared, 0)
        self.assertEqual(first.state.turn, 8)

    def test_noncombat_mode_does_not_allow_attacks(self):
        g = self.game(("Workshop Apprentice 0",), combat=False)
        old = self.put(g, "Workshop Apprentice 0")
        g.state.turn += 1
        self.begin_combat(g)
        self.assertEqual(g.legal_attackers(), ())
        with self.assertRaises(ValueError):
            g.combat((old,))

    def test_cleanup_clears_damage_and_next_turn_tracks_damage_separately(self):
        class MarkDamagePilot(DevelopmentPilot):
            def choose(self, game, actions):
                if game.state.phase == Phase.MAIN2 and game.state.turn == 1:
                    creatures = [i for i in game.state.permanents
                                 if "Creature" in game.state.definition(i).types]
                    for creature in creatures:
                        if not game.state.permanents[creature].damage:
                            game.mark_damage(creature, 1)
                # Isolate damage tracking: do not tap the creature to cast a commander.
                actions = tuple(action for action in actions if action.instance_id != game.state.commander_id)
                return super().choose(game, actions)

        g = self.game(("Workshop Apprentice 0", "Workshop Grove", "Ivory Meadow"), fresh=True)
        report = g.run(MarkDamagePilot(), turns=3)
        self.assertTrue(any(event["kind"] == "damage_cleared" for event in report["events"]))
        self.assertTrue(all(p.damage == 0 for p in g.state.permanents.values()))
        damage_by_turn = [snapshot["turn_combat_damage"] for snapshot in report["snapshots"]]
        self.assertEqual(damage_by_turn, [0, 2, 2])
        self.assertEqual(g.state.combat_damage, sum(damage_by_turn))


if __name__ == "__main__":
    unittest.main()
