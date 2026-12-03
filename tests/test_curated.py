"""Authored card mappings, promotion safeguards, and optional actual-data checks."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from commander_simulator.cards import Coverage
from commander_simulator.curated import (MANIFEST, RULEBOOK_SHA256, build_curated, reviewed_behaviors,
                                          evidence_digest)
from commander_simulator.deck import Deck, parse_deck
from commander_simulator.engine import Game, UnsupportedCardError
from commander_simulator.game_state import Phase, Zone
from commander_simulator.knowledge.repository import KnowledgeRepository
from commander_simulator.mana import mana
from commander_simulator.pilot import DevelopmentPilot


COMMANDER = "Anikthea, Hand of Erebos"
SYTHIS = "Sythis, Harvest's Hand"


def record(name, types, cost="", colors=(), **extra):
    # Original synthetic source payload, not copied card text.
    return {"name": name, "oracle_id": "fixture:" + name, "type_line": types,
            "mana_cost": cost, "color_identity": list(colors), "colors": list(colors),
            "layout": "normal", "oracle_text": "Synthetic identity fixture.",
            "card_faces": [], "rulings": [], **extra}


class FakeRepository:
    def __init__(self, records):
        self.records = records
        self.versions = [{"dataset": "comprehensive_rules", "sha256": RULEBOOK_SHA256}]
        self.source_revision = "test-revision"

    def audit(self, names):
        chosen = [c for c in self.records if c["name"] in names]
        return {"cards": chosen, "missing": [], "ambiguous_imports": {}}

    def review(self, names, question):
        return {"names": names, "question": question, "source_revision": self.source_revision}


class CuratedTests(unittest.TestCase):
    def setUp(self):
        self.records = [
            record(COMMANDER, "Legendary Enchantment Creature — Demigod", "{2}{W}{B}{G}",
                   "WBG", power="4", toughness="4"),
            record("Forest", "Basic Land — Forest", colors="G"),
            record("Plains", "Basic Land — Plains", colors="W"),
            record("Swamp", "Basic Land — Swamp", colors="B"),
            record("Sol Ring", "Artifact", "{1}"),
            record("Command Tower", "Land"),
            record("Arcane Signet", "Artifact", "{2}"),
            record(SYTHIS, "Legendary Enchantment Creature — Nymph", "{G}{W}", "GW",
                   power="1", toughness="2"),
            record("Eidolon of Blossoms", "Enchantment Creature — Spirit", "{2}{G}{G}", "G",
                   power="2", toughness="2"),
            record("Setessan Champion", "Creature — Human Warrior", "{2}{G}", "G",
                   power="1", toughness="3"),
            record("Doubling Season", "Enchantment", "{4}{G}", "G"),
            record("Parallel Lives", "Enchantment", "{3}{G}", "G"),
            record("Song of the Worldsoul", "Enchantment", "{4}{W}{W}", "W"),
            record("Ondu Spiritdancer", "Creature — Kor Cleric", "{4}{W}", "W",
                   power="3", toughness="3"),
            record("Utopia Sprawl", "Enchantment — Aura", "{G}", "G"),
            record("Archon of Sun's Grace", "Creature — Archon", "{2}{W}{W}", "W",
                   power="3", toughness="4"),
            record("Unimplemented Fixture", "Artifact", "{1}"),
        ]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        manifest = Path(tmp.name) / "manifest.json"
        manifest.write_text(json.dumps({"schema_version": 1, "cards": {
            c["name"]: evidence_digest(c) for c in self.records}}))
        patcher = patch("commander_simulator.curated.MANIFEST", manifest)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = FakeRepository(self.records)

    def catalog(self, names):
        return build_curated(self.repo, tuple(names), COMMANDER)

    def test_promote_only_reviewed_handler_with_matching_facts(self):
        c = self.catalog(("Sol Ring", "Unimplemented Fixture", "missing"))
        self.assertEqual(c.audit["Sol Ring"], "supported")
        self.assertEqual(c.audit["Unimplemented Fixture"], "metadata_only")
        self.assertEqual(c.audit["missing"], "unknown")
        self.assertEqual(c.catalog.resolve("Sol Ring").coverage, Coverage.SUPPORTED)
        self.assertEqual(c.catalog.resolve("Unimplemented Fixture").coverage, Coverage.METADATA_ONLY)
        self.records[4]["oracle_text"] = "Revised synthetic evidence."
        c = self.catalog(("Sol Ring",))
        self.assertEqual(c.audit["Sol Ring"], "review_required")
        self.assertEqual(c.catalog.resolve("Sol Ring").coverage, Coverage.METADATA_ONLY)

    def test_new_ruling_or_rulebook_requires_review(self):
        self.records[4]["rulings"] = [{"comment": "New fixture ruling."}]
        self.assertEqual(self.catalog(("Sol Ring",)).audit["Sol Ring"], "review_required")
        self.repo.versions[0]["sha256"] = "changed"
        c = self.catalog(("Forest",))
        self.assertEqual(c.audit["Forest"], "review_required")
        self.assertFalse(c.behaviors)

    def test_commander_identity_mana_is_not_arbitrary(self):
        c = self.catalog(("Command Tower", "Arcane Signet"))
        for n in ("Command Tower", "Arcane Signet"):
            b = c.behaviors[c.catalog.resolve(n).card_id]
            self.assertEqual(set(b.mana_options), {mana("W"), mana("B"), mana("G")})
        self.assertNotIn("Command Tower", reviewed_behaviors(()))
        self.assertEqual(reviewed_behaviors(("U",))["Arcane Signet"].mana_options, (mana("U"),))

    def game(self, initial, *, combat=False):
        main = tuple(initial) + ("Forest",) * (99-len(initial))
        c = self.catalog(main)
        g = Game(Deck(main, (COMMANDER,), ()), c.catalog, c.behaviors, 42, fixed_order=main, combat=combat)
        g.state.turn = 3
        g.enter_phase(Phase.MAIN1)
        return g

    def hand(self, g, name):
        return next(i for i in g.state.zones[Zone.HAND] if g.state.definition(i).name == name)

    def put(self, g, name):
        i = self.hand(g, name)
        g.state.move(i, Zone.HAND, Zone.BATTLEFIELD)
        return i

    def test_cast_and_entrance_distinct_sythis_eidolon_champion(self):
        g = self.game((SYTHIS, "Eidolon of Blossoms", "Setessan Champion",
                       "Doubling Season", "Utopia Sprawl", "Forest"))
        sythis = self.put(g, SYTHIS)
        self.put(g, "Eidolon of Blossoms")
        champion = self.put(g, "Setessan Champion")
        self.put(g, "Doubling Season")
        forest = self.put(g, "Forest")
        spell = self.hand(g, "Utopia Sprawl")
        action = next(a for a in g.legal_actions() if a.instance_id == spell and a.chosen_color == "W")
        g.execute(action, pilot=DevelopmentPilot())
        self.assertEqual(g.state.extra_draws, 3)
        self.assertEqual(g.state.life, 41)
        self.assertEqual(g.state.permanents[champion].plus_counters, 2)
        self.assertEqual(g.state.permanents[spell].attached_to, forest)
        gain = next(e for e in g.events if e["kind"] == "gain_life" and e["source_id"] == sythis)
        entry = next(e for e in g.events if e["kind"] == "enter" and e["instance_id"] == spell)
        self.assertLess(gain["sequence"], entry["sequence"])

    def test_archon_lifelink_grants_and_replacement(self):
        g = self.game(("Archon of Sun's Grace", "Doubling Season", "Parallel Lives"))
        archon = self.put(g, "Archon of Sun's Grace")
        self.put(g, "Doubling Season")
        p = self.hand(g, "Parallel Lives")
        g.move_card(p, Zone.HAND, Zone.BATTLEFIELD)
        g.resolve_stack()
        tokens = tuple(i for i in g.state.permanents if g.state.cards[i].is_token)
        self.assertEqual(len(tokens), 4)
        from commander_simulator.characteristics import battlefield_characteristics
        self.assertTrue(all("lifelink" in battlefield_characteristics(g)[i].keywords for i in tokens))
        g.move_card(archon, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        self.assertTrue(all("lifelink" not in battlefield_characteristics(g)[i].keywords for i in tokens))

    def test_commander_entry_token_copies_and_attack_recursion(self):
        g = self.game(("Doubling Season", "Parallel Lives"), combat=True)
        target = self.hand(g, "Doubling Season")
        second = self.hand(g, "Parallel Lives")
        g.move_card(target, Zone.HAND, Zone.GRAVEYARD)
        commander = g.state.commander_id
        # Controlled handler entry, avoiding unrelated mana sequencing.
        g.move_card(commander, Zone.COMMAND, Zone.BATTLEFIELD)
        g.resolve_stack()
        self.assertEqual(g.state.outcome, "review_required")  # command-zone direct move is gated
        # Actual entry and attack tested using supported cast from command zone.
        g = self.game(("Doubling Season", "Parallel Lives", "Forest", "Forest", "Forest",
                       "Plains", "Swamp"), combat=True)
        target = self.hand(g, "Doubling Season")
        second = self.hand(g, "Parallel Lives")
        g.move_card(target, Zone.HAND, Zone.GRAVEYARD)
        for n in ("Forest", "Forest", "Forest", "Plains", "Swamp"):
            self.put(g, n)
        a = next(a for a in g.legal_actions() if a.instance_id == g.state.commander_id)
        g.execute(a, pilot=DevelopmentPilot())
        self.assertIn(target, g.state.zones[Zone.EXILE])
        first_tokens = tuple(i for i in g.state.permanents if g.state.cards[i].is_token)
        self.assertEqual(len(first_tokens), 1)
        self.assertEqual(g.state.definition(first_tokens[0]).power, "3")
        self.assertIn("Zombie", g.state.definition(first_tokens[0]).subtypes)
        g.move_card(second, Zone.HAND, Zone.GRAVEYARD)
        g.state.turn += 1
        g.enter_phase(Phase.COMBAT)
        g.combat((g.state.commander_id,), pilot=DevelopmentPilot())
        self.assertIn(second, g.state.zones[Zone.EXILE])
        self.assertEqual(sum(g.state.cards[i].is_token for i in g.state.permanents), 3)
        self.assertEqual(g.state.commander_damage, 4)

    def test_ondu_once_per_turn_and_doubling_replacements(self):
        g = self.game(("Ondu Spiritdancer", "Doubling Season", "Parallel Lives"))
        ondu = self.put(g, "Ondu Spiritdancer")
        self.put(g, "Doubling Season")
        p = self.hand(g, "Parallel Lives")
        g.move_card(p, Zone.HAND, Zone.BATTLEFIELD)
        g.resolve_stack()
        copies = [i for i in g.state.permanents if g.state.cards[i].is_token]
        self.assertEqual(len(copies), 4)
        self.assertTrue(all(g.state.definition(i).name == "Parallel Lives" for i in copies))
        accepted = [e for e in g.events if e["kind"] == "trigger" and e["source_id"] == ondu]
        self.assertEqual(len(accepted), 1)
        self.assertIsNone(g.state.outcome)

    def test_legendary_commander_copy_keeps_entrance_trigger_before_sba(self):
        class KeepOriginal(DevelopmentPilot):
            def choose_legend(self,g,candidates):
                return g.state.commander_id
        g=self.game(("Ondu Spiritdancer","Forest","Forest","Forest","Plains","Swamp"),combat=True)
        self.put(g,"Ondu Spiritdancer")
        for n in ("Forest","Forest","Forest","Plains","Swamp"):
            self.put(g,n)
        g.execute(next(a for a in g.legal_actions() if a.instance_id==g.state.commander_id),pilot=KeepOriginal())
        copies=[i for i,c in g.state.cards.items() if c.is_token and c.definition.name==COMMANDER]
        self.assertEqual(len(copies),1)
        copy=copies[0]
        self.assertIn(copy,g.state.ceased_tokens)
        self.assertIn(g.state.commander_id,g.state.permanents)
        self.assertTrue(any(e["kind"]=="trigger" and e["source_id"]==copy and
                            e["effect"]=="exile_enchantment_copy" for e in g.events))
        self.assertIsNone(g.state.outcome)

    def test_keep_commander_copy_does_not_transfer_commander_designation(self):
        class KeepToken(DevelopmentPilot):
            def choose_legend(self,g,candidates):
                return next(i for i in candidates if g.state.cards[i].is_token)
        g=self.game(("Ondu Spiritdancer","Forest","Forest","Forest","Plains","Swamp"),combat=True)
        self.put(g,"Ondu Spiritdancer")
        for n in ("Forest","Forest","Forest","Plains","Swamp"):
            self.put(g,n)
        g.execute(next(a for a in g.legal_actions() if a.instance_id==g.state.commander_id),pilot=KeepToken())
        copy=next(i for i in g.state.permanents if g.state.cards[i].is_token)
        self.assertIn(g.state.commander_id,g.state.zones[Zone.COMMAND])
        g.state.turn+=1
        g.enter_phase(Phase.COMBAT)
        g.combat((copy,),pilot=KeepToken())
        self.assertEqual(g.state.combat_damage,4)
        self.assertEqual(g.state.commander_damage,0)

    def test_legendary_copy_entrance_ability_resolves_after_it_ceases(self):
        g=self.game(("Doubling Season","Forest","Forest","Forest","Plains","Swamp"),combat=True)
        for n in ("Forest","Forest","Forest","Plains","Swamp"):
            self.put(g,n)
        original=g.state.commander_id
        g.execute(next(a for a in g.legal_actions() if a.instance_id==original),pilot=DevelopmentPilot())
        target=self.hand(g,"Doubling Season")
        g.move_card(target,Zone.HAND,Zone.GRAVEYARD)
        duplicate=g.create_copies(original,1,original)[0]
        g.resolve_stack()
        self.assertIn(duplicate,g.state.ceased_tokens)
        self.assertIn(target,g.state.zones[Zone.EXILE])
        self.assertTrue(any(g.state.cards[i].is_token and g.state.definition(i).name=="Doubling Season"
                            for i in g.state.permanents))

    def test_modified_legendary_copy_retains_supertype(self):
        g=self.game((SYTHIS,"Forest","Forest","Forest","Plains","Swamp"))
        target=self.hand(g,SYTHIS)
        g.move_card(target,Zone.HAND,Zone.GRAVEYARD)
        for n in ("Forest","Forest","Forest","Plains","Swamp"):
            self.put(g,n)
        g.execute(next(a for a in g.legal_actions() if a.instance_id==g.state.commander_id),pilot=DevelopmentPilot())
        copied=next(i for i in g.state.permanents if g.state.cards[i].is_token)
        d=g.state.definition(copied)
        self.assertIn("Legendary",d.supertypes)
        self.assertEqual((d.power,d.toughness),("3","3"))
        self.assertEqual(d.colors,("B",))
        self.assertIn(target,g.state.zones[Zone.EXILE])

    def test_ondu_aura_copy_is_attached_and_chooses_color(self):
        g=self.game(("Ondu Spiritdancer","Utopia Sprawl","Forest"))
        self.put(g,"Ondu Spiritdancer")
        self.put(g,"Forest")
        spell=self.hand(g,"Utopia Sprawl")
        action=next(a for a in g.legal_actions() if a.instance_id==spell and a.chosen_color=="W")
        g.execute(action,pilot=DevelopmentPilot())
        self.assertIsNone(g.state.outcome)
        token, = (i for i in g.state.permanents if g.state.cards[i].is_token)
        self.assertEqual(g.state.permanents[token].attached_to,g.state.permanents[spell].attached_to)
        self.assertEqual(g.state.permanents[spell].chosen_color,"W")
        self.assertIn(g.state.permanents[token].chosen_color,"WUBRG")

    def test_unsupported_preflight_keeps_evidence(self):
        c = self.catalog(("Forest", "Unimplemented Fixture"))
        d = Deck(("Forest",)*98 + ("Unimplemented Fixture",), (COMMANDER,), ())
        with self.assertRaises(UnsupportedCardError) as cm:
            Game(d, c.catalog, c.behaviors, 1)
        self.assertEqual(cm.exception.names, ("Unimplemented Fixture",))
        self.assertEqual(cm.exception.review["source_revision"], "test-revision")


@unittest.skipUnless(os.environ.get("MTG_KNOWLEDGE_DB"), "optional local full-source integration")
class ActualSnapshotTests(unittest.TestCase):
    def test_actual_deck_coverage_and_strict_rejection(self):
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        deck = parse_deck(Path("examples/anikthea-canonical.txt").read_text())
        c = build_curated(repo, deck.main + deck.candidates, deck.commanders[0])
        self.assertEqual(sum(v == "supported" for v in c.audit.values()), 80)
        self.assertEqual(len(c.audit), 92)
        main_and_commander = deck.main + deck.commanders
        self.assertEqual(sum(c.audit[n] == "supported" for n in main_and_commander), 91)
        self.assertEqual(sum(c.audit[n] == "supported" for n in set(main_and_commander)), 79)
        with self.assertRaises(UnsupportedCardError):
            Game(deck, c.catalog, c.behaviors, 42)

    def test_actual_smoke_fixture_deterministic(self):
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        deck = parse_deck(Path("examples/anikthea-reviewed-smoke.txt").read_text())
        c = build_curated(repo, deck.main, deck.commanders[0])
        a = Game(deck, c.catalog, c.behaviors, 0, combat=True).run(DevelopmentPilot(), 8)
        b = Game(deck, c.catalog, c.behaviors, 0, combat=True).run(DevelopmentPilot(), 8)
        self.assertEqual(a, b)
        self.assertEqual(a["outcome"], "horizon")

    def test_actual_legendary_copy_no_longer_requires_review(self):
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        deck = parse_deck(Path("examples/anikthea-reviewed-smoke.txt").read_text())
        c = build_curated(repo, deck.main, deck.commanders[0])
        report = Game(deck, c.catalog, c.behaviors, 42, combat=True).run(DevelopmentPilot(), 8)
        self.assertTrue(any(e["kind"] == "legend_choice" for e in report["events"]))
        for event in report["events"]:
            if event["kind"] == "review_required":
                self.assertNotEqual({i["name"] for i in event["evidence"]["cards"]},
                                    {COMMANDER, "Ondu Spiritdancer"})

    def test_actual_eerie_ultimatum_with_aura_and_entrance_trigger(self):
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        names = ("Eerie Ultimatum", "Utopia Sprawl", "Forest", "Plains",
                 "Eidolon of Blossoms", "Sythis, Harvest's Hand", "Swamp")
        main = names + ("Forest",) * 92
        c = build_curated(repo, main, COMMANDER)
        g = Game(Deck(main, (COMMANDER,), ()), c.catalog, c.behaviors, 42, fixed_order=main)
        g.state.turn = 6
        g.enter_phase(Phase.MAIN1)
        ids = dict(zip(names, g.state.zones[Zone.HAND]))
        g.state.move(ids["Forest"], Zone.HAND, Zone.BATTLEFIELD)
        for name in ("Utopia Sprawl", "Plains", "Eidolon of Blossoms", "Sythis, Harvest's Hand"):
            g.state.move(ids[name], Zone.HAND, Zone.GRAVEYARD)
        g.state.mana_pool = mana("W", "W", "B", "B", "B", "G", "G")
        action = next(a for a in g.legal_actions() if a.instance_id == ids["Eerie Ultimatum"])
        g.execute(action, pilot=DevelopmentPilot())
        self.assertIsNone(g.state.outcome)
        self.assertEqual(g.state.extra_draws, 3)
        self.assertEqual(g.state.permanents[ids["Utopia Sprawl"]].attached_to, ids["Forest"])
        self.assertEqual(g.state.spells_cast, 1)
        self.assertEqual(g.state.life, 40)
        event = next(e for e in g.events if e["kind"] == "mass_return")
        self.assertEqual(len(event["returned_ids"]), 4)

    def test_actual_continuous_effects_and_token_characteristics(self):
        from commander_simulator.characteristics import battlefield_characteristics
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        names = ("Starfield of Nyx", "Boon of the Spirit Realm", "Hallowed Haunting",
                 "Enchantress's Presence", SYTHIS, "Utopia Sprawl", "Forest")
        main = names + ("Forest",) * 92
        c = build_curated(repo, main, COMMANDER)
        g = Game(Deck(main, (COMMANDER,), ()), c.catalog, c.behaviors, 42, fixed_order=main)
        g.state.turn = 6
        g.enter_phase(Phase.MAIN1)
        ids = dict(zip(names, g.state.zones[Zone.HAND]))
        for name in names[:5] + ("Forest",):
            g.state.move(ids[name], Zone.HAND, Zone.BATTLEFIELD)
        g.state.mana_pool = mana("G")
        action = next(a for a in g.legal_actions() if a.instance_id == ids["Utopia Sprawl"]
                      and a.chosen_color == "W")
        g.execute(action, pilot=DevelopmentPilot())
        stats = battlefield_characteristics(g)
        self.assertEqual(g.state.permanents[ids["Boon of the Spirit Realm"]].named_counters, {"blessing":1})
        self.assertEqual(stats[ids["Boon of the Spirit Realm"]].power, 6)
        self.assertEqual(stats[ids[SYTHIS]].power, 3)
        self.assertNotIn(ids["Starfield of Nyx"], stats)
        self.assertNotIn(ids["Utopia Sprawl"], stats)
        token, = (i for i in g.state.permanents if g.state.cards[i].is_token)
        self.assertEqual(g.state.definition(token).power, "*")
        self.assertEqual(stats[token].power, 2)
        self.assertEqual(g.state.life, 41)
        self.assertEqual(g.state.extra_draws, 2)

    def test_actual_modal_and_temporary_card_interaction(self):
        from commander_simulator.characteristics import battlefield_characteristics
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        names = ("Felidar Retreat", "Destiny Spinner", "Cacophony Unleashed",
                 "Forest", "Plains", "Swamp", "Doubling Season")
        main = names + ("Forest",) * 92
        c = build_curated(repo, main, COMMANDER)
        g = Game(Deck(main, (COMMANDER,), ()), c.catalog, c.behaviors, 42, fixed_order=main, combat=True)
        g.state.turn = 6
        g.enter_phase(Phase.MAIN1)
        ids = dict(zip(names, g.state.zones[Zone.HAND]))
        for name in ("Felidar Retreat", "Destiny Spinner", "Doubling Season"):
            g.state.move(ids[name], Zone.HAND, Zone.BATTLEFIELD)
        class Cats(DevelopmentPilot):
            def choose_trigger_mode(self, game, item, modes): return 0
        action = next(a for a in g.legal_actions() if a.instance_id == ids["Forest"])
        g.execute(action, pilot=Cats())
        cats = [i for i in g.state.permanents if g.state.cards[i].is_token]
        self.assertEqual(len(cats), 2)
        g.state.mana_pool = mana("G","G","G","G")
        g.execute(next(a for a in g.legal_actions() if a.kind == "activate"
                       and a.target_id == ids["Forest"]))
        self.assertEqual(battlefield_characteristics(g)[ids["Forest"]].power, 3)
        g.state.mana_pool = mana("B","B","G","G","G","G","G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id == ids["Cacophony Unleashed"]))
        self.assertTrue(set(cats) <= g.state.ceased_tokens)
        self.assertIn(ids["Forest"], g.state.zones[Zone.GRAVEYARD])
        self.assertIn(ids["Destiny Spinner"], g.state.permanents)
        self.assertEqual(battlefield_characteristics(g)[ids["Cacophony Unleashed"]].power, 6)

    def test_actual_anikthea_cacophony_doubled_copy_legend_and_cleanup(self):
        from commander_simulator.characteristics import battlefield_characteristics, battlefield_supertypes
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        names = ("Cacophony Unleashed", "Doubling Season", "Mesa Enchantress",
                 "Forest", "Plains", "Swamp", "Forest")
        main = names + ("Forest",) * 92
        c = build_curated(repo, main, COMMANDER)
        g = Game(Deck(main, (COMMANDER,), ()), c.catalog, c.behaviors, 42, fixed_order=main, combat=True)
        g.state.turn = 6
        g.enter_phase(Phase.MAIN1)
        ids = dict(zip(names, g.state.zones[Zone.HAND]))
        g.state.move(ids["Cacophony Unleashed"], Zone.HAND, Zone.GRAVEYARD)
        for name in ("Doubling Season", "Mesa Enchantress"):
            g.state.move(ids[name], Zone.HAND, Zone.BATTLEFIELD)
        g.state.mana_pool = mana("W","B","G","G","G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id == g.state.commander_id),
                  pilot=DevelopmentPilot())
        self.assertIn(ids["Mesa Enchantress"], g.state.permanents)
        self.assertIn(ids["Cacophony Unleashed"], g.state.zones[Zone.EXILE])
        copies = [i for i in g.state.cards if g.state.cards[i].is_token
                  and g.state.definition(i).name == "Cacophony Unleashed"]
        self.assertEqual(len(copies),2)
        token, = (i for i in copies if i in g.state.permanents)
        self.assertEqual(battlefield_characteristics(g)[token].power,6)
        self.assertIn("Legendary",battlefield_supertypes(g)[token])
        g.enter_phase(Phase.CLEANUP)
        g._cleanup_effects()
        self.assertNotIn("Legendary",battlefield_supertypes(g)[token])
        self.assertEqual(battlefield_characteristics(g)[token].power,3)
        self.assertIn("Zombie",g.state.definition(token).subtypes)
        self.assertFalse(any(e["kind"]=="destroy_batch" for e in g.events))

    def test_actual_wake_behemoth_and_anikthea_copy_costs(self):
        from commander_simulator.characteristics import battlefield_characteristics
        from commander_simulator.mana import ManaCost
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        names = ("Mirari's Wake", "Nyxborn Behemoth", "Forest", "Plains", "Swamp",
                 "Enchantress's Presence", "Wild Growth")
        main = names + ("Forest",) * 92
        c = build_curated(repo, main, COMMANDER)
        g = Game(Deck(main, (COMMANDER,), ()), c.catalog, c.behaviors, 42, fixed_order=main, combat=True)
        g.state.turn = 6
        g.enter_phase(Phase.MAIN1)
        ids = dict(zip(names, g.state.zones[Zone.HAND]))
        wake, beast = ids["Mirari's Wake"], ids["Nyxborn Behemoth"]
        g.state.move(wake, Zone.HAND, Zone.GRAVEYARD)
        for n in ("Forest", "Plains", "Swamp", "Enchantress's Presence"):
            g.state.move(ids[n], Zone.HAND, Zone.BATTLEFIELD)
        g.state.move(ids["Wild Growth"], Zone.HAND, Zone.BATTLEFIELD,
                     attached_to=ids["Plains"], attached_to_version=g.state.zone_versions[ids["Plains"]])
        g.state.mana_pool = mana("W","B","G","G","G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id == g.state.commander_id))
        token, = (i for i in g.state.permanents if g.state.cards[i].is_token)
        self.assertEqual(g.state.definition(token).name, "Mirari's Wake")
        self.assertEqual(battlefield_characteristics(g)[token].power,4)
        self.assertEqual(g.casting_cost(beast), ManaCost.parse("{6}{G}{G}"))
        self.assertEqual(set(next(s.options for s in g.sources() if s.source_id==ids["Plains"])),
                         {mana("W","W","G")})
        g.state.mana_pool = mana(*("G",)*8)
        g.execute(next(a for a in g.legal_actions() if a.instance_id==beast))
        self.assertEqual(battlefield_characteristics(g)[beast].power,11)
        g.state.mana_pool = mana("G","G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id==beast and a.sacrifice_id==token))
        self.assertIn(token,g.state.ceased_tokens)
        self.assertEqual(battlefield_characteristics(g)[beast].power,10)
        self.assertIn("indestructible",battlefield_characteristics(g)[beast].keywords)

    def test_actual_saga_chapters_doubling_and_fresh_anikthea_copy(self):
        from commander_simulator.characteristics import battlefield_characteristics
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        names = ("Battle at the Helvault", "Battle for Bretagard", "Binding the Old Gods",
                 "The Eldest Reborn", "Doubling Season", "Nyxborn Behemoth", "Forest")
        main = names + ("Forest",) * 92
        c = build_curated(repo, main, COMMANDER)
        self.assertTrue(all(v == "supported" for v in c.audit.values()))
        g = Game(Deck(main, (COMMANDER,), ()), c.catalog, c.behaviors, 42, fixed_order=main, combat=True)
        g.state.turn = 5
        g.enter_phase(Phase.MAIN1)
        ids = dict(zip(names, g.state.zones[Zone.HAND]))
        ds, bret, hel, binding, eldest, beast = (ids[n] for n in (
            "Doubling Season", "Battle for Bretagard", "Battle at the Helvault",
            "Binding the Old Gods", "The Eldest Reborn", "Nyxborn Behemoth"))
        g.state.move(ds,Zone.HAND,Zone.BATTLEFIELD)
        g.state.move(beast,Zone.HAND,Zone.GRAVEYARD)
        for saga in (bret,hel,binding,eldest):
            g.move_card(saga,Zone.HAND,Zone.BATTLEFIELD)
            g.resolve_stack()
            self.assertEqual(g.state.permanents[saga].named_counters["lore"],2)
        self.assertEqual(sum(g.state.definition(i).name=="Human Warrior Token" for i in g.state.permanents),2)
        self.assertEqual(sum(g.state.definition(i).name=="Elf Warrior Token" for i in g.state.permanents),2)
        self.assertTrue(any(e["kind"]=="trigger_no_legal_target" and e.get("reason")=="inert_opponents" for e in g.events))
        g.state.turn += 1
        g.enter_phase(Phase.MAIN1)
        for saga in (bret,hel,binding,eldest):
            self.assertIn(saga,g.state.zones[Zone.GRAVEYARD])
        self.assertIn(beast,g.state.permanents)
        avacyn, = (i for i in g.state.permanents if g.state.definition(i).name=="Avacyn")
        self.assertTrue({"flying","vigilance","indestructible"} <= battlefield_characteristics(g)[avacyn].keywords)
        g.state.mana_pool=mana("W","B","G","G","G")
        class ChooseSaga(DevelopmentPilot):
            def choose_graveyard_target(self, game, item, candidates):
                return hel if hel in candidates else super().choose_graveyard_target(game,item,candidates)
        g.execute(next(a for a in g.legal_actions() if a.instance_id==g.state.commander_id),pilot=ChooseSaga())
        copies=[i for i in g.state.permanents if g.state.cards[i].is_token and g.state.definition(i).name=="Battle at the Helvault"]
        self.assertEqual(len(copies),2)
        self.assertTrue(all(g.state.permanents[i].named_counters["lore"]==2 for i in copies))

    def test_actual_linked_exile_and_colored_cycling(self):
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        names = ("Battle at the Helvault", "Grasp of Fate", "Cast Out", "Eidolon of Blossoms",
                 "Enchantress's Presence", "Doubling Season", "Plains")
        main = names + ("Forest",) * 92
        c = build_curated(repo, main, COMMANDER)
        self.assertTrue(all(v == "supported" for v in c.audit.values()))
        g = Game(Deck(main, (COMMANDER,), ()), c.catalog, c.behaviors, 42, fixed_order=main, combat=True)
        g.state.turn = 6
        g.enter_phase(Phase.MAIN1)
        ids = dict(zip(names, g.state.zones[Zone.HAND]))
        eid, presence, hel = (ids[n] for n in ("Eidolon of Blossoms","Enchantress's Presence","Battle at the Helvault"))
        for n in ("Doubling Season","Eidolon of Blossoms","Enchantress's Presence"):
            g.state.move(ids[n],Zone.HAND,Zone.BATTLEFIELD)
        # Two entry chapters require two choices at stack placement.
        class Blink(DevelopmentPilot):
            def choose_linked_exile_target(self, game, item, candidates):
                selected = eid if item.chapter_number == 1 else presence
                return selected if selected in candidates else None
        pilot = Blink()
        g.state.mana_pool = mana("W","W","G","G","G","G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id==hel),pilot=pilot)
        self.assertEqual({l.target_id for l in g.linked_exiles},{eid,presence})
        self.assertTrue(all(i in g.state.zones[Zone.EXILE] for i in (eid,presence)))
        draws = g.state.extra_draws
        g.state.turn += 1
        g.enter_phase(Phase.MAIN1)
        self.assertIn(hel,g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(g.linked_exiles,[])
        self.assertTrue(all(i in g.state.permanents for i in (eid,presence)))
        self.assertEqual(g.state.extra_draws-draws,2)
        self.assertEqual(len([e for e in g.events if e["kind"]=="linked_return"]),2)
        # Only white can pay Cast Out's cycling ability. No casting trigger.
        cast_out=ids["Cast Out"]
        g.state.mana_pool=mana("G")
        self.assertFalse(any(a.kind=="cycle" and a.instance_id==cast_out for a in g.legal_actions()))
        g.state.mana_pool=mana("W")
        g.execute(next(a for a in g.legal_actions() if a.kind=="cycle" and a.instance_id==cast_out),pilot=pilot)
        self.assertIn(cast_out,g.state.zones[Zone.GRAVEYARD])
        self.assertFalse(any(e["kind"]=="cast" and e["instance_id"]==cast_out for e in g.events))
        # Grasp chooses no opposing targets and never offers own targets.
        grasp=ids["Grasp of Fate"]
        g.state.mana_pool=mana("W","W","G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id==grasp and a.kind=="cast"),pilot=pilot)
        self.assertEqual(g.linked_exiles,[])
        self.assertTrue(any(e["kind"]=="grasp_targets" and e["selected_ids"]==[] for e in g.events))

    def test_actual_advanced_lands_coverage_and_replay(self):
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        deck = parse_deck(Path("examples/anikthea-canonical.txt").read_text())
        c = build_curated(repo, deck.main + deck.candidates, deck.commanders[0])
        lands = [n for n in deck.main if c.catalog.resolve(n).is_land]
        self.assertEqual(len(lands),35)
        self.assertEqual(sum(c.audit[n] == "supported" for n in lands),34)
        deck = parse_deck(Path("examples/anikthea-advanced-land-smoke.txt").read_text())
        c = build_curated(repo, deck.main, deck.commanders[0])
        self.assertTrue(all(v == "supported" for v in c.audit.values()))
        a = Game(deck,c.catalog,c.behaviors,7,combat=True).run(DevelopmentPilot(),8)
        b = Game(deck,c.catalog,c.behaviors,7,combat=True).run(DevelopmentPilot(),8)
        self.assertEqual(a,b)
        self.assertEqual(a["schema_version"],16)

    def test_actual_protection_hybrid_equipment_and_tutor(self):
        from commander_simulator.characteristics import battlefield_keywords
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        names = ("Greater Auramancy", "Sterling Grove", "Privileged Position",
                 "Heroic Intervention", "Lightning Greaves", "Sanctum Weaver", "Forest")
        main = names + ("Enchantress's Presence",) + ("Forest",) * 91
        c = build_curated(repo, main, COMMANDER)
        self.assertTrue(all(v == "supported" for v in c.audit.values()))
        g = Game(Deck(main, (COMMANDER,), ()), c.catalog, c.behaviors, 42,
                 fixed_order=main, combat=True)
        g.state.turn = 5
        g.enter_phase(Phase.MAIN1)
        aur, grove, pos, heroic, greaves, weaver, forest = g.state.zones[Zone.HAND]
        pilot = DevelopmentPilot()
        def cast(i, *symbols):
            g.state.mana_pool = mana(*symbols)
            g.execute(next(a for a in g.legal_actions() if a.kind == "cast" and a.instance_id == i), pilot=pilot)
        g.state.move(forest, Zone.HAND, Zone.BATTLEFIELD)
        cast(weaver, "G", "G")
        cast(greaves, "C", "C")
        g.execute(next(a for a in g.legal_actions() if a.instance_id == greaves
                       and a.target_id == weaver), pilot=pilot)
        self.assertTrue({"haste", "shroud"} <= battlefield_keywords(g)[weaver])
        cast(pos, "G", "W", "G", "C", "C")
        self.assertEqual(g.state.definition(pos).mana_value, 5)
        self.assertTrue(g.can_target(forest))
        self.assertFalse(g.can_target(forest, by_opponent=True))
        self.assertTrue(g.can_target(pos, by_opponent=True))
        cast(aur, "W", "C")
        cast(grove, "G", "W")
        self.assertFalse(g.can_target(aur))
        self.assertFalse(g.can_target(grove))
        cast(heroic, "C", "G")
        self.assertTrue(all("indestructible" in v for v in battlefield_keywords(g).values()))
        g.state.mana_pool = mana("C")
        g.execute(next(a for a in g.legal_actions() if a.instance_id == grove and a.kind == "activate"), pilot=pilot)
        self.assertIn(grove, g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(g.state.definition(g.state.zones[Zone.LIBRARY][0]).name, "Enchantress's Presence")
        self.assertTrue(g.can_target(aur))
        g._cleanup_effects()
        self.assertNotIn("indestructible", battlefield_keywords(g)[forest])

    def test_actual_defensive_cards_and_whip(self):
        from commander_simulator.characteristics import battlefield_keywords
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        names = ("Whip of Erebos", "Courser of Kruphix", "Doomwake Giant",
                 "Authority of the Consuls", "Ghostly Prison", "Sphere of Safety", "Forest")
        main = names + ("Forest",) * 92
        c = build_curated(repo, main, COMMANDER)
        self.assertTrue(all(v == "supported" for v in c.audit.values()))
        g = Game(Deck(main, (COMMANDER,), ()), c.catalog, c.behaviors, 42,
                 fixed_order=main, combat=True)
        g.state.turn = 5
        g.enter_phase(Phase.MAIN1)
        whip, courser, doomwake, authority, prison, sphere, forest = g.state.zones[Zone.HAND]
        for i in (whip, authority, prison, sphere, doomwake):
            g.move_card(i, Zone.HAND, Zone.BATTLEFIELD)
            g.resolve_stack()
        self.assertEqual(g.state.life, 40)
        self.assertFalse(g.state.permanents[doomwake].tapped)
        self.assertTrue(g.opponent_entry_tapped(("Creature","Enchantment")))
        self.assertFalse(g.opponent_entry_tapped(("Land",)))
        self.assertEqual(g.opponent_attack_tax(), 7)
        self.assertEqual(g.opponent_attack_tax(planeswalker=True), 5)
        self.assertIn("lifelink", battlefield_keywords(g)[doomwake])
        g.move_card(courser, Zone.HAND, Zone.GRAVEYARD)
        g.state.mana_pool = mana("B","B","G","G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id == whip and a.target_id == courser),
                  pilot=DevelopmentPilot())
        self.assertTrue({"haste", "lifelink"} <= battlefield_keywords(g)[courser])
        self.assertEqual(g.revealed_library_top(), g.state.zones[Zone.LIBRARY][0])
        top = g.revealed_library_top()
        g.execute(next(a for a in g.legal_actions() if a.kind == "land" and a.instance_id == top),
                  pilot=DevelopmentPilot())
        self.assertEqual(g.state.life, 41)
        self.assertEqual(g.opponent_attack_tax(), 8)
        self.assertEqual(len([e for e in g.events if e["kind"] == "opponent_team_minus_pt"]), 2)
        self.assertTrue(all(e["affected_ids"] == [] for e in g.events if e["kind"] == "opponent_team_minus_pt"))
        g.enter_phase(Phase.END)
        self.assertIn(courser, g.state.zones[Zone.EXILE])
        self.assertIsNone(g.revealed_library_top())
        self.assertEqual(g.opponent_attack_tax(), 7)

    def test_actual_stackable_taxes_and_constellation(self):
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        names = ("Ghostly Prison", "Sphere of Safety", "Doomwake Giant", "Authority of the Consuls",
                 "Doubling Season", "Forest", "Plains")
        main = names + ("Forest",) * 92
        c = build_curated(repo, main, COMMANDER)
        g = Game(Deck(main,(COMMANDER,),()),c.catalog,c.behaviors, 9,fixed_order=main)
        prison,sphere,doomwake,authority,doubler,forest,plains = g.state.zones[Zone.HAND]
        for i in (prison,sphere,doomwake,authority,doubler):
            g.move_card(i,Zone.HAND,Zone.BATTLEFIELD)
            g.resolve_stack()
        # Two copies of each permanent are created by Doubling Season.
        g.create_copies(prison,1,prison)
        g.resolve_stack()
        g.create_copies(sphere,1,sphere)
        g.resolve_stack()
        self.assertEqual(g.opponent_attack_tax(), 6 + 3*9)
        self.assertEqual(g.opponent_attack_tax(planeswalker=True), 3*9)
        self.assertEqual(g.state.life,40)
        self.assertEqual(len([e for e in g.events if e["kind"] == "opponent_team_minus_pt"]), 7)
        g.move_card(authority, Zone.BATTLEFIELD, Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertFalse(g.opponent_entry_tapped(("Creature",)))
        self.assertEqual(g.opponent_attack_tax(),6+3*8)

    def test_actual_prairie_and_composer(self):
        repo = KnowledgeRepository(Path(os.environ["MTG_KNOWLEDGE_DB"]))
        self.assertEqual(repo.source_revision,
                         "ea98ec5efbbdba2f54f858bff4c2de68ccad82cef5e5a6c7a14681fedeceebc8")
        self.assertTrue(any(v["dataset"] == "comprehensive_rules" and
                            v["sha256"] == RULEBOOK_SHA256 for v in repo.versions))
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))["cards"]
        for name in ("Sungrass Prairie", "Composer of Spring"):
            card = repo.card(name)
            self.assertIsNotNone(card)
            self.assertEqual(evidence_digest(card), manifest[name], name)
        prairie_record = repo.card("Sungrass Prairie")
        self.assertEqual(prairie_record["oracle_text"].strip(), "{1}, {T}: Add {G}{W}.")
        composer_record = repo.card("Composer of Spring")
        self.assertIn("six or more enchantments", composer_record["oracle_text"])
        self.assertIn("creature or land card", composer_record["oracle_text"])
        names = ("Sungrass Prairie", "Composer of Spring", "Forest", "Wild Growth",
                 "Sythis, Harvest's Hand", "Plains", "Swamp")
        main = names + ("Forest",) * 92
        c = build_curated(repo, main, COMMANDER)
        self.assertTrue(all(v == "supported" for v in c.audit.values()), c.audit)
        g = Game(Deck(main, (COMMANDER,), ()), c.catalog, c.behaviors, 42, fixed_order=main)
        g.state.turn = 4
        g.enter_phase(Phase.MAIN1)
        prairie, composer, forest, aura, sythis, plains, swamp = g.state.zones[Zone.HAND]
        g.state.move(prairie, Zone.HAND, Zone.BATTLEFIELD)
        src = next(s for s in g.sources() if s.source_id == prairie)
        self.assertEqual(src.options, ())
        self.assertEqual(src.paid_options, (mana("G","W"),))
        self.assertFalse(any(a.kind=="cast" and a.instance_id==sythis for a in g.legal_actions()))
        g.state.move(forest, Zone.HAND, Zone.BATTLEFIELD)
        g.execute(next(a for a in g.legal_actions() if a.kind=="cast" and a.instance_id==sythis))
        self.assertIn(sythis, g.state.permanents)
        g.state.move(composer, Zone.HAND, Zone.BATTLEFIELD)
        g.state.mana_pool = mana("G")
        g.execute(next(a for a in g.legal_actions() if a.kind=="cast" and a.instance_id==aura))
        self.assertIn(plains, g.state.permanents)
        self.assertTrue(g.state.permanents[plains].tapped)
        self.assertEqual(g.state.lands_played, 0)
