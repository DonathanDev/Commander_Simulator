"""Original synthetic records shaped like bulk JSON; no real card text."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from commander_simulator.scryfall import build_cache, write_cache, EvidenceCatalog
from commander_simulator.cards import Coverage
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
