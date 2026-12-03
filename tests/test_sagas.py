"""Saga entry and turn lore, chapter scheduling, and reviewed chapter effects."""
import unittest
from collections import Counter

from commander_simulator.behaviors import Behavior, TokenSpec
from commander_simulator.cards import CardCatalog, CardDefinition, Coverage
from commander_simulator.characteristics import battlefield_characteristics
from commander_simulator.curated import reviewed_behaviors
from commander_simulator.deck import Deck
from commander_simulator.engine import Game
from commander_simulator.game_state import Phase, Zone
from commander_simulator.mana import mana
from commander_simulator.pilot import DevelopmentPilot

BRETAGARD = "Battle for Bretagard"
BINDING = "Binding the Old Gods"
HELVAULT = "Battle at the Helvault"
ELDEST = "The Eldest Reborn"
HUMAN = "Human Warrior Token"
ELF = "Elf Warrior Token"
SEASON = "Doubling Season"
EERIE = "Eerie Ultimatum"
COMMANDER = "Anikthea, Hand of Erebos"


class SagaTests(unittest.TestCase):
    def game(self, opening, extra=(), *, pilot=None):
        fixtures = {
            "Forest": (("Land",), None, "G", ("Forest",), (), None),
            "Plains": (("Land",), None, "W", ("Plains",), (), None),
            "Swamp": (("Land",), None, "B", ("Swamp",), (), None),
            "Canopy Vista": (("Land",), None, "WG", ("Forest", "Plains"), (), None),
            BRETAGARD: (("Enchantment",), "{1}{G}{W}", "WG", ("Saga",), (), None),
            BINDING: (("Enchantment",), "{2}{B}{G}", "BG", ("Saga",), (), None),
            HELVAULT: (("Enchantment",), "{4}{W}{W}", "W", ("Saga",), (), None),
            ELDEST: (("Enchantment",), "{4}{B}", "B", ("Saga",), (), None),
            SEASON: (("Enchantment",), "{4}{G}", "G", (), (), None),
            EERIE: (("Sorcery",), "{W}{W}{B}{B}{B}{G}{G}", "WBG", (), (), None),
            "Starfield Mystic": (("Creature",), "{1}{W}", "W", ("Human", "Cleric"), (), ("2", "2")),
            "Test Creature": (("Creature",), "{2}", "W", (), (), ("2", "3")),
            "Test Artifact": (("Artifact",), "{1}", "", (), (), None),
            COMMANDER: (("Enchantment", "Creature"), "{2}{W}{B}{G}", "WBG",
                        ("Demigod",), ("Legendary",), ("4", "4")),
        }
        behaviors = reviewed_behaviors(tuple("WBG"))
        behaviors["Test Creature"] = Behavior()
        behaviors["Test Artifact"] = Behavior()
        defs = []
        for n, (types, cost, colors, subs, supers, pt) in fixtures.items():
            defs.append(CardDefinition(n, n, cost, types, tuple(colors), (), "saga-fixture",
                Coverage.SUPPORTED, subtypes=subs, supertypes=supers, colors=tuple(colors),
                power=pt[0] if pt else None, toughness=pt[1] if pt else None,
                layout="saga" if "Saga" in subs else "normal"))
        main = tuple(opening) + ("Forest",) * (7-len(opening)) + tuple(extra)
        main += ("Forest",) * (99-len(main))
        g = Game(Deck(main, (COMMANDER,), ()), CardCatalog(tuple(defs)), behaviors,
                 42, fixed_order=main, combat=True)
        g.state.turn = 4
        g._pilot = pilot or DevelopmentPilot()
        g.enter_phase(Phase.MAIN1)
        return g

    def find(self, g, name, zone=Zone.HAND):
        return next(i for i in g.state.zones[zone] if g.state.definition(i).name == name)

    def put(self, g, name, destination=Zone.BATTLEFIELD, source=Zone.HAND):
        i = self.find(g, name, source)
        g.state.move(i, source, destination)
        return i

    def enter_saga(self, g, name, source=Zone.HAND, resolve=True):
        i = self.find(g, name, source)
        g.move_card(i, source, Zone.BATTLEFIELD)
        if resolve:
            g.resolve_stack()
        return i

    def cast(self, g, name, pool):
        i = self.find(g, name)
        g.state.mana_pool = pool
        action = next(a for a in g.legal_actions() if a.instance_id == i and a.kind == "cast")
        g.execute(action, pilot=g._pilot)
        return i

    def next_main(self, g):
        g.state.turn += 1
        g.enter_phase(Phase.MAIN1)

    def lore(self, g, i):
        return g.state.permanents[i].named_counters.get("lore", 0)

    def tokens(self, g):
        return Counter(g.state.definition(i).name for i in g.state.permanents
                       if g.state.cards[i].is_token)

    def test_cast_lore_chapters_and_sacrifice(self):
        g = self.game((BRETAGARD, "Starfield Mystic"))
        mystic = self.put(g, "Starfield Mystic")
        saga = self.cast(g, BRETAGARD, mana("G", "W", "G"))
        self.assertEqual(self.lore(g, saga), 1)
        self.assertEqual(self.tokens(g), {HUMAN: 1})
        self.next_main(g)
        self.assertEqual(self.lore(g, saga), 2)
        self.assertEqual(self.tokens(g), {HUMAN: 1, ELF: 1})
        self.next_main(g)
        self.assertIn(saga, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(self.tokens(g), {HUMAN: 2, ELF: 2})
        self.assertEqual(g.state.permanents[mystic].plus_counters, 1)
        self.assertEqual(g.state.spells_cast, 1)
        self.assertIsNone(g.state.outcome)

    def test_entry_lore_doubles_but_turn_based_counter_does_not(self):
        g = self.game((BRETAGARD, SEASON))
        self.put(g, SEASON)
        saga = self.enter_saga(g, BRETAGARD, resolve=False)
        self.assertEqual(self.lore(g, saga), 2)
        self.assertEqual({i.chapter_number for i in g.stack if i.source_id == saga}, {1, 2})
        g.resolve_stack()
        self.assertEqual(self.tokens(g), {HUMAN: 2, ELF: 2})
        self.next_main(g)
        self.assertIn(saga, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(self.tokens(g), {HUMAN: 4, ELF: 4})

    def test_four_plus_entry_counters_queue_all_chapters_and_delay_sacrifice(self):
        g = self.game((BRETAGARD, SEASON))
        season = self.put(g, SEASON)
        g.create_copies(season, 1, season)
        g.resolve_stack()
        saga = self.enter_saga(g, BRETAGARD, resolve=False)
        self.assertEqual(self.lore(g, saga), 8)  # original and two doubles
        chapters = [i for i in g.stack if i.source_id == saga]
        self.assertEqual(sorted(i.chapter_number for i in chapters), [1, 2, 3])
        self.assertIn(saga, g.state.permanents)
        # Explicitly resolve final chapter first and check a fresh SBA.
        final = next(i for i in chapters if i.chapter_number == 3)
        g.stack.remove(final)
        g._resolve_trigger(final)
        g._priority_boundary()
        self.assertIn(saga, g.state.permanents)
        g.resolve_stack()
        self.assertIn(saga, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(self.tokens(g), {SEASON: 2, HUMAN: 8, ELF: 8})

    def test_pending_chapter_resolves_after_source_departure(self):
        g = self.game((BRETAGARD,))
        saga = self.enter_saga(g, BRETAGARD, resolve=False)
        self.assertEqual(g.stack[-1].chapter_number, 1)
        g.move_card(saga, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertEqual(self.tokens(g), {HUMAN: 1})
        self.assertIn(saga, g.state.zones[Zone.GRAVEYARD])

    def test_new_saga_object_has_fresh_lore_and_chapters(self):
        g = self.game((BRETAGARD,))
        saga = self.enter_saga(g, BRETAGARD)
        self.next_main(g)
        self.assertEqual(self.lore(g, saga), 2)
        copy, = g.create_copies(saga, 1, saga)
        self.assertEqual(self.lore(g, copy), 1)
        g.resolve_stack()
        self.assertEqual(self.lore(g, saga), 2)
        g.move_card(saga, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.move_card(saga, Zone.GRAVEYARD, Zone.BATTLEFIELD)
        self.assertEqual(self.lore(g, saga), 1)
        g.resolve_stack()
        self.assertEqual(self.tokens(g), {BRETAGARD: 1, HUMAN: 3, ELF: 1})

    def test_simultaneous_return_does_not_apply_entering_doubling_season_to_lore(self):
        g = self.game((EERIE, BRETAGARD, SEASON))
        saga = self.put(g, BRETAGARD, Zone.GRAVEYARD)
        self.put(g, SEASON, Zone.GRAVEYARD)
        self.cast(g, EERIE, mana("W","W","B","B","B","G","G"))
        self.assertEqual(self.lore(g, saga), 1)
        # Season is present by the time chapter I resolves, so its tokens double.
        self.assertEqual(self.tokens(g), {HUMAN: 2})

    def test_preexisting_doubling_season_applies_to_mass_return_lore(self):
        g = self.game((EERIE, BRETAGARD, SEASON))
        self.put(g, SEASON)
        saga = self.put(g, BRETAGARD, Zone.GRAVEYARD)
        self.cast(g, EERIE, mana("W","W","B","B","B","G","G"))
        self.assertEqual(self.lore(g, saga), 2)
        self.assertEqual(self.tokens(g), {HUMAN: 2, ELF: 2})

    def test_anikthea_modified_saga_token_uses_lore_and_sacrifices(self):
        g = self.game((BRETAGARD,))
        original = self.put(g, BRETAGARD, Zone.GRAVEYARD)
        g.state.mana_pool = mana("W","B","G","G","G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id==g.state.commander_id),
                  pilot=g._pilot)
        self.assertIn(original, g.state.zones[Zone.EXILE])
        token, = (i for i in g.state.permanents if g.state.definition(i).name == BRETAGARD)
        self.assertTrue(g.state.cards[token].is_token)
        self.assertEqual(self.lore(g, token), 1)
        self.assertEqual(set(g.state.definition(token).subtypes), {"Saga","Zombie"})
        self.assertEqual(battlefield_characteristics(g)[token].power, 3)
        self.next_main(g)
        self.next_main(g)
        self.assertIn(token, g.state.ceased_tokens)
        self.assertIn(original, g.state.zones[Zone.EXILE])

    def test_bretagard_distinct_names_and_same_batch_timestamps(self):
        g = self.game((BRETAGARD,))
        saga = self.enter_saga(g, BRETAGARD)
        self.next_main(g)
        human = next(i for i in g.state.permanents if g.state.definition(i).name==HUMAN)
        g.create_copies(human, 2, saga)
        g.resolve_stack()
        g.state.permanents[human].plus_counters = 1
        g.state.permanents[human].tapped = True
        # Eligible artifact and non-eligible enchantment-only token.
        g.create_tokens(TokenSpec("Artifact Token", ("Artifact",)), 1, saga)
        g.create_tokens(TokenSpec("Enchantment Token", ("Enchantment",)), 1, saga)
        g.resolve_stack()
        existing = set(g.state.permanents)
        self.next_main(g)
        self.assertEqual(self.tokens(g), {HUMAN: 4, ELF: 2, "Artifact Token": 2, "Enchantment Token": 1})
        new = set(g.state.permanents)-existing
        self.assertEqual(len(new), 3)
        self.assertEqual(len({g.state.permanents[i].entered_timestamp for i in new}), 1)
        self.assertEqual({g.state.definition(i).name for i in new}, {HUMAN, ELF, "Artifact Token"})
        copied_human, = (i for i in new if g.state.definition(i).name == HUMAN)
        self.assertFalse(g.state.permanents[copied_human].tapped)
        self.assertEqual(g.state.permanents[copied_human].plus_counters, 0)

    def test_bretagard_mixed_copy_batch_uses_preexisting_doubling_season_only(self):
        g = self.game((BRETAGARD, SEASON))
        self.put(g, SEASON, Zone.GRAVEYARD)
        g.state.mana_pool = mana("W","B","G","G","G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id == g.state.commander_id),
                  pilot=g._pilot)
        # The copied Season is a creature as well as an enchantment, so it
        # is eligible for chapter III even though the original card isn't.
        self.assertEqual(self.tokens(g), {SEASON: 1})
        saga = self.enter_saga(g, BRETAGARD)
        self.assertEqual(self.lore(g, saga), 2)
        self.assertEqual(self.tokens(g), {SEASON: 1, HUMAN: 2, ELF: 2})
        before = set(g.state.permanents)
        self.next_main(g)
        self.assertEqual(self.tokens(g), {SEASON: 3, HUMAN: 4, ELF: 4})
        new = set(g.state.permanents)-before
        self.assertEqual(len(new), 6)
        self.assertEqual(len({g.state.permanents[i].entered_timestamp for i in new}), 1)

    def test_bretagard_rejects_duplicate_name_selection_before_creating_copies(self):
        class Duplicate(DevelopmentPilot):
            def choose_distinct_tokens(self, game, source, candidates):
                return candidates
        g = self.game((BRETAGARD,), pilot=Duplicate())
        saga = self.enter_saga(g, BRETAGARD)
        self.next_main(g)
        human, = (i for i in g.state.permanents if g.state.definition(i).name == HUMAN)
        g.create_copies(human, 1, saga)
        g.resolve_stack()
        before = set(g.state.permanents)
        with self.assertRaisesRegex(ValueError, "different names"):
            self.next_main(g)
        self.assertEqual(set(g.state.permanents), before)

    def test_simultaneous_main_lore_placements_precede_trigger_order(self):
        class Observe(DevelopmentPilot):
            def __init__(self):
                self.observed = []
            def order_triggers(self, game, pending):
                chapters = tuple(i for i in pending if i.chapter_number is not None)
                if len(chapters) == 2:
                    self.observed.append({i.source_id:game.state.permanents[i.source_id].named_counters["lore"]
                                          for i in chapters})
                return super().order_triggers(game,pending)
        pilot = Observe()
        g = self.game((BRETAGARD,BINDING),pilot=pilot)
        a = self.enter_saga(g,BRETAGARD)
        b = self.enter_saga(g,BINDING)
        self.next_main(g)
        self.assertEqual(pilot.observed, [{a:2,b:2}])

    def test_recrossed_threshold_triggers_again_not_earlier_chapters(self):
        g = self.game((BRETAGARD,))
        saga = self.enter_saga(g,BRETAGARD)
        self.next_main(g)
        # Fixture removes a counter to isolate threshold detection; no
        # general counter-removal spell is authored in the current scope.
        g.state.permanents[saga].named_counters["lore"] = 1
        g.add_named_counters(saga,"lore",1)
        self.assertEqual([i.chapter_number for i in g.stack],[2])
        g.resolve_stack()
        self.assertEqual(self.tokens(g), {HUMAN:1,ELF:2})

    def test_bretagard_chapter_three_allows_zero_copies(self):
        class NoCopies(DevelopmentPilot):
            def choose_distinct_tokens(self, game, source, candidates):
                return ()
        g = self.game((BRETAGARD,), pilot=NoCopies())
        saga = self.enter_saga(g, BRETAGARD)
        self.next_main(g)
        self.next_main(g)
        self.assertEqual(self.tokens(g), {HUMAN: 1, ELF: 1})
        self.assertIn(saga, g.state.zones[Zone.GRAVEYARD])

    def test_binding_missing_opponent_target_and_searches_nonbasic_forest(self):
        class Vista(DevelopmentPilot):
            def choose_search_lands(self, game, candidates, maximum):
                return (next(i for i in candidates if game.state.definition(i).name=="Canopy Vista"),)
        g = self.game((BINDING, "Test Artifact"), extra=("Canopy Vista",), pilot=Vista())
        artifact = self.put(g, "Test Artifact")
        saga = self.enter_saga(g, BINDING, resolve=False)
        self.assertEqual(g.stack, [])
        self.assertTrue(any(e["kind"]=="trigger_no_legal_target" for e in g.events))
        self.assertIn(artifact, g.state.permanents)
        self.assertEqual(self.lore(g, saga), 1)
        self.next_main(g)
        vista = self.find(g, "Canopy Vista", Zone.BATTLEFIELD)
        self.assertTrue(g.state.permanents[vista].tapped)
        self.assertEqual(self.lore(g, saga), 2)
        self.assertTrue(any(e["kind"]=="shuffle" for e in g.events))

    def test_binding_chapter_three_snapshots_creatures_and_expires(self):
        g = self.game((BINDING, "Test Creature", "Starfield Mystic"))
        first = self.put(g, "Test Creature")
        saga = self.enter_saga(g, BINDING)
        self.next_main(g)
        self.next_main(g)
        late = self.put(g, "Starfield Mystic")
        self.assertIn("deathtouch", battlefield_characteristics(g)[first].keywords)
        self.assertNotIn("deathtouch", battlefield_characteristics(g)[late].keywords)
        self.assertIn(saga, g.state.zones[Zone.GRAVEYARD])
        g.enter_phase(Phase.CLEANUP)
        g._cleanup_effects()
        self.assertNotIn("deathtouch", battlefield_characteristics(g)[first].keywords)

    def test_eldest_chapter_three_targets_own_supported_graveyard_creature(self):
        g = self.game((ELDEST, "Test Creature", "Test Artifact"))
        target = self.put(g, "Test Creature", Zone.GRAVEYARD)
        artifact = self.put(g, "Test Artifact", Zone.GRAVEYARD)
        saga = self.enter_saga(g, ELDEST)
        self.next_main(g)
        self.assertIn(saga, g.state.permanents)
        self.next_main(g)
        self.assertIn(target, g.state.permanents)
        self.assertIn(artifact, g.state.zones[Zone.GRAVEYARD])
        self.assertIn(saga, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(sum(e["kind"]=="opponent_scope_noop" for e in g.events), 2)

    def test_eldest_still_sacrifices_with_no_target(self):
        g = self.game((ELDEST,))
        saga = self.enter_saga(g, ELDEST)
        self.next_main(g)
        self.next_main(g)
        self.assertIn(saga, g.state.zones[Zone.GRAVEYARD])
        self.assertFalse(g.stack)
        self.assertIsNone(g.state.outcome)

    def test_eldest_target_version_validation_on_return_to_same_graveyard(self):
        g = self.game((ELDEST, "Test Creature"))
        creature = self.put(g, "Test Creature", Zone.GRAVEYARD)
        saga = self.enter_saga(g, ELDEST)
        self.next_main(g)
        # Effect placement of a lore counter uses the ordinary counter primitive.
        g.add_named_counters(saga, "lore", 1)
        item = g.stack[-1]
        self.assertEqual(item.chapter_number, 3)
        self.assertEqual(item.target_id, creature)
        g.state.move(creature, Zone.GRAVEYARD, Zone.HAND)
        g.state.move(creature, Zone.HAND, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn(creature, g.state.zones[Zone.GRAVEYARD])
        self.assertIn(saga, g.state.zones[Zone.GRAVEYARD])
        self.assertTrue(any(e["kind"]=="trigger_fizzled" for e in g.events))

    def test_helvault_policy_zero_targets_and_legendary_avacyn(self):
        g = self.game((HELVAULT, SEASON, "Test Creature"))
        creature = self.put(g, "Test Creature")
        self.put(g, SEASON)
        saga = self.enter_saga(g, HELVAULT)
        self.assertEqual(self.lore(g, saga), 2)
        self.assertIn(creature, g.state.permanents)
        # Chapter III creates two Avacyns via Season; legend SBA leaves one.
        self.next_main(g)
        self.assertIn(saga, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(self.tokens(g), {"Avacyn": 1})
        avacyn, = (i for i in g.state.permanents if g.state.definition(i).name=="Avacyn")
        d = g.state.definition(avacyn)
        stats = battlefield_characteristics(g)[avacyn]
        self.assertEqual(d.colors, ("W",))
        self.assertEqual(d.supertypes, ("Legendary",))
        self.assertEqual(d.subtypes, ("Angel",))
        self.assertEqual((stats.power, stats.toughness), (8, 8))
        self.assertTrue({"flying","vigilance","indestructible"} <= stats.keywords)
        created = [i for i in g.state.cards if g.state.cards[i].is_token and g.state.definition(i).name=="Avacyn"]
        self.assertEqual(len(created), 2)
        self.assertEqual(sum(i in g.state.ceased_tokens for i in created), 1)
        self.assertEqual(sum(e["kind"]=="helvault_exile_skipped" for e in g.events), 2)


if __name__ == "__main__":
    unittest.main()
