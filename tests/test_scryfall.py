"""Original synthetic records shaped like bulk JSON; no real card text."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from commander_simulator.scryfall import build_cache, write_cache, EvidenceCatalog
from commander_simulator.cards import CardCatalog, Coverage
from commander_simulator.deck import Deck
from commander_simulator.engine import Game, UnsupportedCardError

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cards = self.root / "cards.json"
        self.rulings = self.root / "rulings.json"
        self.rows = [
            {"id":"print-a", "oracle_id":"oracle-a", "name":"Trial Grove",
             "layout":"normal", "type_line":"Land", "color_identity":["G"],
             "oracle_text":"Synthetic example."},
            {"id":"print-b", "oracle_id":"oracle-b", "name":"Twin Archive // Twin Hall",
             "layout":"transform", "type_line":"Enchantment // Land",
             "color_identity":["W", "G"], "card_faces":[
                 {"name":"Twin Archive", "type_line":"Enchantment", "mana_cost":"{1}{W}", "oracle_text":"Front fixture."},
                 {"name":"Twin Hall", "type_line":"Land", "oracle_text":"Back fixture."}]},
            {"id":"print-c", "oracle_id":"oracle-c", "name":"Empty Record",
             "type_line":"Artifact", "mana_cost":"{1}", "color_identity":[]},
        ]
        self.rules = [
            {"oracle_id":"oracle-a", "source":"wotc", "published_at":"2025-01-02", "comment":"Synthetic ruling A."},
            {"oracle_id":"oracle-a", "source":"scryfall", "published_at":"2024-01-01", "comment":"Synthetic ruling B."},
            {"oracle_id":"oracle-b", "source":"wotc", "published_at":"2025-03-03", "comment":"Synthetic face ruling."},
            {"oracle_id":"not-selected", "source":"wotc", "published_at":"2025-01-01", "comment":"Excluded fixture."},
        ]
        self.save()

    def save(self):
        self.cards.write_text(json.dumps(self.rows), encoding="utf-8")
        self.rulings.write_text(json.dumps(self.rules), encoding="utf-8")

    def test_join_and_source_order(self):
        self.rules.append(self.rules[0])
        self.save()
        cache = build_cache(self.cards, self.rulings, ("trial grove", "Twin Archive // Twin Hall", "Missing"))
        self.assertEqual(len(cache["cards"]), 2)
        self.assertEqual(cache["missing"], ["Missing"])
        record = next(x for x in cache["cards"] if x["oracle_id"] == "oracle-a")
        self.assertEqual([r["source"] for r in record["rulings"]], ["scryfall", "wotc"])
        self.assertEqual(len(record["rulings"]), 2)

    def test_full_faces_and_metadata_only(self):
        cache = build_cache(self.cards, self.rulings, ("Twin Archive // Twin Hall",))
        evidence = EvidenceCatalog(cache)
        report = evidence.review(("Twin Archive // Twin Hall",), "Which face?")
        self.assertEqual(report["status"], "review_required")
        self.assertEqual(len(report["cards"][0]["card_faces"]), 2)
        definition = evidence.metadata_catalog().resolve("Twin Archive // Twin Hall")
        self.assertEqual(definition.coverage, Coverage.METADATA_ONLY)
        self.assertEqual(definition.fixed_cost().total, 2)

    def test_normal_card_characteristics(self):
        name = "Trial Enchanter"
        self.rows.append({
            "id": "print-d", "oracle_id": "oracle-d", "name": name,
            "layout": "normal", "type_line": "Legendary Enchantment Creature — Human Wizard",
            "mana_cost": "{1}{W}", "color_identity": ["W", "B"],
            "colors": ["W"], "power": "*", "toughness": "1+*",
        })
        self.save()
        cache = build_cache(self.cards, self.rulings, (name,))
        definition = EvidenceCatalog(cache).metadata_catalog().resolve(name)
        self.assertEqual(definition.types, ("Enchantment", "Creature"))
        self.assertEqual(definition.supertypes, ("Legendary",))
        self.assertEqual(definition.subtypes, ("Human", "Wizard"))
        self.assertEqual(definition.colors, ("W",))
        self.assertEqual(definition.color_identity, ("W", "B"))
        self.assertEqual((definition.power, definition.toughness), ("*", "1+*"))
        self.assertEqual(definition.layout, "normal")
        self.assertEqual(definition.coverage, Coverage.METADATA_ONLY)

    def test_front_face_characteristics_not_back_or_identity(self):
        record = self.rows[1]
        record["card_faces"][0].update(
            type_line="Enchantment Creature — Time Lord Wizard", colors=["W"], power="2", toughness="3")
        record["card_faces"][1].update(type_line="Artifact Creature — Construct", colors=["G"],
                                       power="6", toughness="6")
        self.save()
        cache = build_cache(self.cards, self.rulings, (record["name"],))
        evidence = EvidenceCatalog(cache)
        definition = evidence.metadata_catalog().resolve(record["name"])
        self.assertEqual(definition.types, ("Enchantment", "Creature"))
        self.assertEqual(definition.subtypes, ("Time Lord", "Wizard"))
        self.assertEqual(definition.colors, ("W",))
        self.assertEqual(definition.color_identity, ("W", "G"))
        self.assertEqual((definition.power, definition.toughness), ("2", "3"))
        self.assertEqual(definition.layout, "transform")
        self.assertEqual(evidence.review((record["name"],))["cards"][0]["card_faces"][1]["power"], "6")

    def test_supertypes_and_plane_subtype(self):
        self.rows[0]["type_line"] = "Basic Snow Land — Forest"
        self.rows[0]["colors"] = []
        self.rows.append({"id": "print-d", "oracle_id": "oracle-d", "name": "Trial Plane",
                          "type_line": "Plane — Far Away", "layout": "planar"})
        self.save()
        cache = build_cache(self.cards, self.rulings, ("Trial Grove", "Trial Plane"))
        catalog = EvidenceCatalog(cache).metadata_catalog()
        land = catalog.resolve("Trial Grove")
        self.assertEqual(land.supertypes, ("Basic", "Snow"))
        self.assertEqual(land.subtypes, ("Forest",))
        self.assertEqual(land.colors, ())
        self.assertEqual((land.power, land.toughness), (None, None))
        self.assertEqual(catalog.resolve("Trial Plane").subtypes, ("Far Away",))

    def test_authored_metadata_optional_field_compatibility(self):
        legacy = {
            "card_id": "legacy", "name": "Legacy Fixture", "mana_cost": "{2}",
            "types": ["Artifact"], "color_identity": [], "roles": [],
            "source_revision": "fixture", "coverage": "metadata_only",
        }
        updated = {
            **legacy, "card_id": "updated", "name": "Updated Fixture",
            "types": ["Creature", "Artifact"], "colors": ["B"], "color_identity": ["B"],
            "subtypes": ["Construct"], "supertypes": ["Legendary"],
            "power": "3", "toughness": "*", "layout": "normal",
        }
        path = self.root / "authored.json"
        path.write_text(json.dumps({"schema_version": 1, "cards": [legacy, updated]}),
                        encoding="utf-8")
        catalog = CardCatalog.from_file(path)
        older = catalog.resolve("Legacy Fixture")
        self.assertEqual((older.colors, older.subtypes, older.supertypes), ((), (), ()))
        self.assertEqual((older.power, older.toughness, older.layout), (None, None, "normal"))
        newer = catalog.resolve("Updated Fixture")
        self.assertEqual((newer.colors, newer.subtypes, newer.supertypes),
                         (("B",), ("Construct",), ("Legendary",)))
        self.assertEqual((newer.power, newer.toughness, newer.layout), ("3", "*", "normal"))

    def test_empty_vs_missing(self):
        cache = build_cache(self.cards, self.rulings, ("Empty Record", "Absent"))
        report = EvidenceCatalog(cache).review(("Empty Record", "Absent"))
        self.assertEqual(report["cards"][0]["rulings"], [])
        self.assertEqual(report["missing"], ["Absent"])

    def test_ambiguity_never_guessed(self):
        self.rows.append(dict(self.rows[0], oracle_id="different-oracle"))
        self.save()
        cache = build_cache(self.cards, self.rulings, ("Trial Grove",))
        self.assertEqual(cache["cards"], [])
        self.assertEqual(cache["ambiguous"], {"Trial Grove": ["different-oracle", "oracle-a"]})

    def test_revision_changes_when_ruling_changes(self):
        cache = build_cache(self.cards, self.rulings, ("Trial Grove",))
        self.rules[0]["comment"] = "Updated synthetic note."
        self.save()
        changed = build_cache(self.cards, self.rulings, ("Trial Grove",))
        self.assertNotEqual(cache["source_revision"], changed["source_revision"])

    def test_engine_preflight_exposes_cached_rulings(self):
        cache = build_cache(self.cards, self.rulings, ("Trial Grove", "Empty Record"))
        evidence = EvidenceCatalog(cache)
        deck = Deck(("Trial Grove",) * 99, ("Empty Record",), ())
        with self.assertRaises(UnsupportedCardError) as cm:
            Game(deck, evidence.metadata_catalog(), {}, 42)
        self.assertEqual(cm.exception.review["source_revision"], cache["source_revision"])
        record = next(c for c in cm.exception.review["cards"] if c["name"] == "Trial Grove")
        self.assertEqual(len(record["rulings"]), 2)
        self.assertEqual(cm.exception.review["status"], "review_required")

    def test_round_trip(self):
        cache = build_cache(self.cards, self.rulings, ("Trial Grove",))
        path = self.root / "cache.json"
        write_cache(cache, path)
        loaded = EvidenceCatalog.from_file(path)
        self.assertEqual(loaded.cache, cache)
        self.assertEqual(loaded.review(("Trial Grove",))["cards"][0]["rulings"][0]["oracle_id"], "oracle-a")

if __name__ == "__main__":
    unittest.main()
