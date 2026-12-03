"""Whip of Erebos: static lifelink, reanimation and zone-change replacement."""
import unittest

from commander_simulator.behaviors import Behavior, TokenSpec, TriggerSpec
from commander_simulator.cards import CardCatalog, CardDefinition, Coverage
from commander_simulator.characteristics import battlefield_keywords
from commander_simulator.curated import reviewed_behaviors
from commander_simulator.deck import Deck
from commander_simulator.engine import Game
from commander_simulator.events import StackItem
from commander_simulator.game_state import Phase, Zone
from commander_simulator.mana import mana
from commander_simulator.pilot import DevelopmentPilot


WHIP = "Whip of Erebos"
TARGET = "Test Creature"
ENCHANTMENT_CREATURE = "Test Enchantment Creature"
OBSERVER = "Graveyard Observer"
NONCREATURE = "Test Enchantment"
BEHEMOTH = "Nyxborn Behemoth"
HELV = "Battle at the Helvault"
COMMANDER = "Test Commander"
PAYMENT = mana("B", "B", "G", "G")


class TestPilot(DevelopmentPilot):
    def __init__(self, commander_to_command=True, blink_target=None):
        self.commander_to_command = commander_to_command
        self.blink_target = blink_target

    def choose_commander_zone(self, game, zone):
        return self.commander_to_command

    def choose_linked_exile_target(self, game, item, candidates):
        return self.blink_target if self.blink_target in candidates else None


class WhipTests(unittest.TestCase):
    def game(self, opening=(WHIP, TARGET), *, pilot=None):
        data = {
            "Forest": (("Land",), None, "G", ("Forest",), (), None),
            WHIP: (("Artifact", "Enchantment"), "{2}{B}{B}", "B", (),
                   ("Legendary",), None),
            TARGET: (("Creature",), "{2}", "G", (), (), ("3", "3")),
            ENCHANTMENT_CREATURE: (("Creature", "Enchantment"), "{2}", "G", (), (), ("2", "2")),
            OBSERVER: (("Creature",), "{2}", "G", (), (), ("2", "2")),
            NONCREATURE: (("Enchantment",), "{1}", "B", (), (), None),
            BEHEMOTH: (("Enchantment", "Creature"), "{10}{G}{G}", "G", ("Beast",), (), ("10", "10")),
            HELV: (("Enchantment",), "{4}{W}{W}", "W", ("Saga",), (), None),
            COMMANDER: (("Creature",), "{2}{W}{B}{G}", "WBG", (), ("Legendary",), ("4", "4")),
        }
        handlers = reviewed_behaviors(tuple("WBG"))
        handlers.update({
            TARGET: Behavior(copyable=True, triggers=(TriggerSpec("self_enter", "draw"),)),
            ENCHANTMENT_CREATURE: Behavior(copyable=True),
            OBSERVER: Behavior(triggers=(TriggerSpec("dies", "draw"),
                                         TriggerSpec("graveyard_from_battlefield", "draw", "Enchantment"))),
            NONCREATURE: Behavior(),
            COMMANDER: Behavior(),
        })
        definitions = tuple(
            CardDefinition(name, name, cost, types, tuple(colors), (), "whip-fixture",
                           Coverage.SUPPORTED, colors=tuple(colors), subtypes=subtypes,
                           supertypes=supers, power=pt[0] if pt else None,
                           toughness=pt[1] if pt else None,
                           layout="saga" if "Saga" in subtypes else "normal")
            for name, (types, cost, colors, subtypes, supers, pt) in data.items()
        )
        main = tuple(opening) + ("Forest",) * (99 - len(opening))
        game = Game(Deck(main, (COMMANDER,), ()), CardCatalog(definitions), handlers,
                    42, fixed_order=main, combat=True)
        game.state.turn = 4
        game._pilot = pilot or TestPilot()
        game.enter_phase(Phase.MAIN1)
        return game

    def put(self, g, name, destination=Zone.BATTLEFIELD, source=Zone.HAND):
        i = next(i for i in g.state.zones[source] if g.state.definition(i).name == name)
        g.state.move(i, source, destination)
        return i

    def activate(self, g, source, target, pool=PAYMENT):
        g.state.mana_pool = pool
        action = next(a for a in g.legal_actions() if a.kind == "activate"
                      and a.instance_id == source and a.target_id == target)
        g.execute(action, pilot=g._pilot)
        return action

    def setup_return(self, g, target=TARGET):
        whip = self.put(g, WHIP)
        i = self.put(g, target, Zone.GRAVEYARD)
        self.activate(g, whip, i)
        return whip, i

    def finish_turn(self, g):
        g.enter_phase(Phase.END)
        g.resolve_stack()

    def assert_exiled(self, g, i):
        self.assertIn(i, g.state.zones[Zone.EXILE])
        self.assertNotIn(i, g.state.permanents)
        self.assertNotIn(i, g.state.zones[Zone.GRAVEYARD])
        self.assertIsNone(g.state.outcome)
        g.state.assert_invariants()

    def test_static_lifelink_grants_current_and_later_creatures(self):
        g = self.game((WHIP, TARGET, ENCHANTMENT_CREATURE))
        target = self.put(g, TARGET)
        self.assertNotIn("lifelink", battlefield_keywords(g)[target])
        whip = self.put(g, WHIP)
        later = self.put(g, ENCHANTMENT_CREATURE)
        self.assertIn("lifelink", battlefield_keywords(g)[target])
        self.assertIn("lifelink", battlefield_keywords(g)[later])
        self.assertNotIn("lifelink", battlefield_keywords(g)[whip])
        g.move_card(whip, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        self.assertNotIn("lifelink", battlefield_keywords(g)[target])
        self.assertNotIn("lifelink", battlefield_keywords(g)[later])

    def test_reanimate_cost_taps_whip_and_grants_haste_for_combat(self):
        g = self.game()
        whip, target = self.setup_return(g)
        self.assertTrue(g.state.permanents[whip].tapped)
        self.assertEqual(g.state.mana_spent, 4)
        self.assertEqual(g.state.extra_draws, 1)
        self.assertIn("haste", battlefield_keywords(g)[target])
        self.assertIn("lifelink", battlefield_keywords(g)[target])
        self.assertEqual(g.state.permanents[target].entered_turn, g.state.turn)
        self.assertFalse(g.state.permanents[target].tapped)
        g.enter_phase(Phase.COMBAT)
        self.assertIn(target, g.legal_attackers())
        life = g.state.life
        g.combat((target,), pilot=g._pilot)
        self.assertEqual(g.state.combat_damage, 3)
        self.assertEqual(g.state.life, life + 3)
        self.finish_turn(g)
        self.assert_exiled(g, target)
        self.assertEqual(g.state.extra_draws, 1)

    def test_only_creature_cards_in_graveyard_targetable_with_black_pips(self):
        g = self.game((WHIP, TARGET, NONCREATURE, ENCHANTMENT_CREATURE))
        whip = self.put(g, WHIP)
        target = self.put(g, TARGET, Zone.GRAVEYARD)
        noncreature = self.put(g, NONCREATURE, Zone.GRAVEYARD)
        # A token in the graveyard before state-based actions is not a creature card.
        token, = g.create_tokens(TokenSpec("Creature Token", ("Creature",), power=1, toughness=1), 1, whip)
        g.state.move(token, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.state.mana_pool = mana("G", "G", "G", "G")
        self.assertFalse(any(a.kind == "activate" and a.instance_id == whip for a in g.legal_actions()))
        g.state.mana_pool = PAYMENT
        options = {a.target_id for a in g.legal_actions() if a.kind == "activate" and a.instance_id == whip}
        self.assertEqual(options, {target})
        self.assertNotIn(noncreature, options)
        self.assertNotIn(token, options)

    def test_activation_is_sorcery_timing_and_tapped_source_is_unavailable(self):
        g = self.game()
        whip = self.put(g, WHIP)
        target = self.put(g, TARGET, Zone.GRAVEYARD)
        g.enter_phase(Phase.COMBAT)
        g.state.mana_pool = PAYMENT
        self.assertFalse(any(a.kind == "activate" and a.instance_id == whip for a in g.legal_actions()))
        g.enter_phase(Phase.MAIN2)
        g.state.mana_pool = PAYMENT
        self.assertTrue(any(a.kind == "activate" and a.instance_id == whip for a in g.legal_actions()))
        g.state.permanents[whip].tapped = True
        self.assertFalse(any(a.kind == "activate" and a.instance_id == whip for a in g.legal_actions()))

    def test_graveyard_target_object_change_fizzles(self):
        g = self.game()
        whip = self.put(g, WHIP)
        target = self.put(g, TARGET, Zone.GRAVEYARD)
        g.stack.append(StackItem(99, "activation", whip, whip, event="whip_reanimate",
                                 source_version=g.state.zone_versions[whip],
                                 target_id=target, target_version=g.state.zone_versions[target]))
        g.state.move(target, Zone.GRAVEYARD, Zone.HAND)
        g.state.move(target, Zone.HAND, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn(target, g.state.zones[Zone.GRAVEYARD])
        self.assertNotIn(target, g.state.permanents)
        self.assertEqual(g.state.extra_draws, 0)

    def test_source_departure_after_activation_does_not_invalidate_ability(self):
        g = self.game()
        whip = self.put(g, WHIP)
        target = self.put(g, TARGET, Zone.GRAVEYARD)
        g.stack.append(StackItem(99, "activation", whip, whip, event="whip_reanimate",
                                 source_version=g.state.zone_versions[whip],
                                 target_id=target, target_version=g.state.zone_versions[target]))
        g.state.move(whip, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn(target, g.state.permanents)
        self.assertIn("haste", battlefield_keywords(g)[target])
        self.assertNotIn("lifelink", battlefield_keywords(g)[target])
        self.finish_turn(g)
        self.assert_exiled(g, target)

    def test_source_departure_after_resolution_does_not_cancel_delay(self):
        g = self.game()
        whip, target = self.setup_return(g)
        g.move_card(whip, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn("haste", battlefield_keywords(g)[target])
        self.assertNotIn("lifelink", battlefield_keywords(g)[target])
        self.finish_turn(g)
        self.assert_exiled(g, target)

    def test_lethal_damage_is_exile_replacement_and_no_dies_trigger(self):
        g = self.game((WHIP, TARGET, OBSERVER))
        self.put(g, OBSERVER)
        _, target = self.setup_return(g)
        draws = g.state.extra_draws
        g.mark_damage(target, 3)
        g.resolve_stack()
        self.assert_exiled(g, target)
        self.assertEqual(g.state.extra_draws, draws)
        self.assertFalse(any(e["kind"] == "dies" and e.get("instance_id") == target
                             for e in g.events))

    def test_sacrifice_exiles_enchantment_creature_instead_of_graveyard(self):
        g = self.game((WHIP, ENCHANTMENT_CREATURE, OBSERVER, BEHEMOTH))
        self.put(g, OBSERVER)
        beast = self.put(g, BEHEMOTH)
        _, target = self.setup_return(g, ENCHANTMENT_CREATURE)
        draws = g.state.extra_draws
        g.state.mana_pool = mana("G", "G")
        action = next(a for a in g.legal_actions() if a.kind == "activate" and a.instance_id == beast
                      and a.sacrifice_id == target)
        g.execute(action, pilot=g._pilot)
        self.assert_exiled(g, target)
        self.assertEqual(g.state.extra_draws, draws)
        self.assertIn("indestructible", battlefield_keywords(g)[beast])

    def test_bounce_and_tuck_are_both_replaced_with_exile(self):
        for destination in (Zone.HAND, Zone.LIBRARY):
            with self.subTest(destination=destination):
                g = self.game()
                _, target = self.setup_return(g)
                g.move_card(target, Zone.BATTLEFIELD, destination)
                g.resolve_stack()
                self.assert_exiled(g, target)
                self.assertNotIn(target, g.state.zones[destination])

    def test_explicit_exile_is_not_replaced_and_new_object_escapes_delay(self):
        g = self.game((WHIP, TARGET, HELV))
        _, target = self.setup_return(g)
        g._pilot.blink_target = target
        saga = next(i for i in g.state.zones[Zone.HAND] if g.state.definition(i).name == HELV)
        g.move_card(saga, Zone.HAND, Zone.BATTLEFIELD)
        g.resolve_stack()
        self.assert_exiled(g, target)
        self.assertTrue(any(link.source_id == saga and link.target_id == target for link in g.linked_exiles))
        self.assertFalse(any(e["kind"] == "whip_exile_replacement"
                             and e.get("instance_id") == target for e in g.events))
        g.move_card(saga, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn(target, g.state.permanents)
        self.assertNotIn("haste", battlefield_keywords(g)[target])
        self.assertEqual(g.state.extra_draws, 2)
        self.finish_turn(g)
        self.assertIn(target, g.state.permanents)
        g.move_card(target, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn(target, g.state.zones[Zone.GRAVEYARD])

    def test_copy_does_not_inherit_whip_effects(self):
        g = self.game()
        whip, target = self.setup_return(g)
        copy, = g.create_copies(target, 1, whip)
        g.resolve_stack()
        self.assertNotIn("haste", battlefield_keywords(g)[copy])
        self.assertIn("lifelink", battlefield_keywords(g)[copy])
        self.finish_turn(g)
        self.assert_exiled(g, target)
        self.assertIn(copy, g.state.permanents)

    def test_mixed_death_batch_only_actual_graveyard_entries_trigger(self):
        g = self.game((WHIP, TARGET, ENCHANTMENT_CREATURE, OBSERVER))
        self.put(g, OBSERVER)
        other = self.put(g, ENCHANTMENT_CREATURE)
        _, target = self.setup_return(g)
        draws = g.state.extra_draws
        g._move_to_graveyard_batch((target, other), {target: "destroy", other: "destroy"})
        g.resolve_stack()
        self.assert_exiled(g, target)
        self.assertIn(other, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(g.state.extra_draws, draws + 2)

    def test_whip_commander_end_step_exile_offers_command_zone(self):
        for choose_command in (True, False):
            with self.subTest(choose_command=choose_command):
                g = self.game((WHIP,), pilot=TestPilot(commander_to_command=choose_command))
                whip = self.put(g, WHIP)
                target = g.state.commander_id
                g.state.move(target, Zone.COMMAND, Zone.GRAVEYARD)
                self.activate(g, whip, target)
                self.assertIn(target, g.state.permanents)
                self.finish_turn(g)
                self.assertIn(target, g.state.zones[Zone.COMMAND if choose_command else Zone.EXILE])
                self.assertIsNone(g.state.outcome)

    def test_whip_replaces_commander_bounce_before_command_zone_choice(self):
        g = self.game((WHIP,))
        whip = self.put(g, WHIP)
        target = g.state.commander_id
        g.state.move(target, Zone.COMMAND, Zone.GRAVEYARD)
        self.activate(g, whip, target)
        g.move_card(target, Zone.BATTLEFIELD, Zone.HAND)
        g.resolve_stack()
        self.assertIn(target, g.state.zones[Zone.COMMAND])
        self.assertNotIn(target, g.state.zones[Zone.HAND])
        self.assertIsNone(g.state.outcome)


if __name__ == "__main__":
    unittest.main()
