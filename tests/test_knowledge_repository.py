"""Local, entirely synthetic fixtures for the versioned knowledge repository."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from uuid import UUID

from commander_simulator.cards import Coverage
from commander_simulator.deck import Deck
from commander_simulator.engine import Game, UnsupportedCardError
from commander_simulator.knowledge.importer import build_database
from commander_simulator.knowledge.repository import AmbiguousCardError, KnowledgeRepository


def uid(value: int) -> str:
    return str(UUID(int=value))


def card(n, name, *, type_line="Artifact", oracle_text="Synthetic test fixture.", **extra):
    return {
        "object": "card", "id": uid(100 + n), "oracle_id": uid(n), "name": name,
        "layout": "normal", "type_line": type_line, "mana_cost": "{1}",
        "cmc": 1.0, "color_identity": [], "colors": [], "oracle_text": oracle_text,
        **extra,
    }


def face(name):
    return {
        "object": "card_face", "name": name, "mana_cost": "{1}",
        "type_line": "Artifact", "oracle_text": "Synthetic copy text.", "colors": [],
    }


RULEBOOK = """Synthetic test rules
These rules are effective as of November 6, 2026.

Contents

1. Fixture Concepts
111. Tokens
6. Fixture Procedures
603. Triggers
614. Replacement
Glossary
Credits

1. Fixture Concepts

111. Tokens
111.1. Token test markers are represented in this fixture.
111.1a A marker may have a synthetic name and subtype.

6. Fixture Procedures

603. Triggers
603.1. Test trigger section.
603.1a Synthetic triggered markers refer to rule 614.1.
603.2. Fixture observers register events.

614. Replacement
614.1. Synthetic replacement operations double tokens; see rule 111.1a.
614.1a A copy operation is an original fixture example.
614.2. Fixture operations remain deterministic.

616. Replacement Ordering
616.1. Choose a simulated replacement order.

Glossary

Fixture Marker
A local example object used only in repository unit tests.

Fixture Copy
A synthetic duplication test.

Credits
Fixture Authors
"""


class KnowledgeRepositoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cards_path = self.root / "oracle_cards.json"
        self.rulings_path = self.root / "rulings.json"
        self.rules_path = self.root / "rules.txt"
        self.db_path = self.root / "knowledge.sqlite3"
        self.cards = [
            card(1, "Trial Grove", type_line="Basic Land — Forest", mana_cost="",
                 color_identity=["G"], oracle_text="Synthetic token marker."),
            card(2, "Trial Sovereign", type_line="Legendary Creature — Wizard",
                 color_identity=["G"], colors=["G"], power="2", toughness="3",
                 mana_cost="{1}{G}", oracle_text="Synthetic trigger when tokens appear."),
            card(3, "Twin Face // Twin Hall", layout="transform",
                 type_line="Artifact // Artifact", card_faces=[face("Twin Face"), face("Twin Hall")]),
            card(4, "Twin Face // Other Hall", layout="transform",
                 type_line="Artifact // Artifact", card_faces=[face("Twin Face"), face("Other Hall")]),
            card(5, "Twin Hall"),
            card(6, "Shared Name"),
            card(7, "Shared Name"),
            card(8, "Empty Rulings"),
        ]
        self.rulings = [
            {"object": "ruling", "oracle_id": uid(1), "source": "wotc",
             "published_at": "2025-01-01", "comment": "Synthetic later ruling."},
            {"object": "ruling", "oracle_id": uid(1), "source": "scryfall",
             "published_at": "2024-01-01", "comment": "Synthetic earlier ruling."},
            {"object": "ruling", "oracle_id": uid(3), "source": "wotc",
             "published_at": "2025-03-02", "comment": "Synthetic paired-face ruling."},
        ]
        self.write_sources()
        build_database(self.cards_path, self.rulings_path, self.rules_path, self.db_path)
        self.repo = KnowledgeRepository(self.db_path)

    def write_sources(self):
        self.cards_path.write_text(json.dumps(self.cards), encoding="utf-8")
        self.rulings_path.write_text(json.dumps(self.rulings), encoding="utf-8")
        self.rules_path.write_text(RULEBOOK, encoding="utf-8")

    def test_exact_full_name_and_alias_lookup(self):
        self.assertEqual(self.repo.card("  tRiAl   GrOvE  ")["oracle_id"], uid(1))
        self.assertEqual(self.repo.card("Twin Face // Other Hall")["oracle_id"], uid(4))
        self.assertEqual(self.repo.card("other hall")["oracle_id"], uid(4))
        # Exact logical name must take priority over an ambiguous face lookup.
        self.assertEqual(self.repo.card("Twin Hall")["oracle_id"], uid(5))
        self.assertIsNone(self.repo.card("Trial"))
        self.assertIsNone(self.repo.card("Twinn Hall"))

    def test_audit_requires_full_logical_name(self):
        audit = self.repo.audit(("Other Hall", "Twin Face", "Twin Face // Other Hall", "Shared Name"))
        self.assertEqual(audit["missing"], ["Other Hall", "Twin Face"])
        self.assertEqual([c["name"] for c in audit["cards"]], ["Twin Face // Other Hall"])
        self.assertIn("Shared Name", audit["ambiguous_imports"])

    def test_never_guess_ambiguous_names_or_aliases(self):
        for name, expected in (("Shared Name", {uid(6), uid(7)}),
                               ("Twin Face", {uid(3), uid(4)})):
            with self.subTest(name=name):
                with self.assertRaises(AmbiguousCardError) as cm:
                    self.repo.card(name)
                self.assertEqual(cm.exception.name, name)
                self.assertEqual({row["oracle_id"] for row in cm.exception.matches}, expected)

    def test_complete_faces_and_card_rulings(self):
        card_result = self.repo.card("Twin Face // Twin Hall")
        self.assertEqual([row["name"] for row in card_result["card_faces"]],
                         ["Twin Face", "Twin Hall"])
        self.assertEqual(len(card_result["rulings"]), 1)
        self.assertEqual(card_result["rulings"][0]["oracle_id"], uid(3))
        grove = self.repo.card("Trial Grove")
        self.assertEqual([r["published_at"] for r in grove["rulings"]],
                         ["2024-01-01", "2025-01-01"])
        self.assertEqual([r["source"] for r in grove["rulings"]], ["scryfall", "wotc"])
        self.assertEqual(grove["coverage"], "metadata_only")
        self.assertEqual(self.repo.card("Empty Rulings")["rulings"], [])

    def test_rule_exact_lookup_children_references_glossary(self):
        row = self.repo.rule("603.1a")
        self.assertEqual(row["kind"], "subrule")
        self.assertEqual(row["parent_id"], "603.1")
        self.assertIn("614.1", row["text"])
        self.assertIsNone(self.repo.rule("603.9"))
        self.assertEqual([r["rule_id"] for r in self.repo.children("603")], ["603.1", "603.2"])
        self.assertEqual([r["rule_id"] for r in self.repo.children("603.1")], ["603.1a"])
        refs = self.repo.references("603.1a")
        self.assertEqual([r["target_rule_id"] for r in refs], ["614.1"])
        self.assertEqual(refs[0]["parent_id"], "614")
        self.assertEqual(self.repo.glossary("  fixture   marker ")[0]["term"], "Fixture Marker")
        self.assertFalse(self.repo.glossary("not present"))

    def test_search_limits_and_literal_query_safety(self):
        found = self.repo.search_rules("copy replacement tokens", limit=2)
        self.assertTrue(found)
        self.assertLessEqual(len(found), 2)
        self.assertTrue(any(any(word in row["text"].casefold()
                                for word in ("copy", "replacement", "tokens")) for row in found))
        self.assertEqual(self.repo.search_rules("the rules and of a"), [])
        self.assertEqual(self.repo.search_rules("zzzzxyzz"), [])
        # This syntax must not become arbitrary SQL or raw FTS operators.
        before = hashlib.sha256(self.db_path.read_bytes()).hexdigest()
        self.assertIsNone(self.repo.card('" OR 1=1; DROP TABLE cards; --'))
        self.assertIsNone(self.repo.rule("' OR 1=1 --"))
        self.assertLessEqual(len(self.repo.search_rules('copy OR * NEAR(tokens) " ; DROP TABLE rules;',
                                                       limit=3)), 3)
        self.assertEqual(before, hashlib.sha256(self.db_path.read_bytes()).hexdigest())
        for bad in (0, 101, True):
            with self.assertRaises(ValueError):
                self.repo.search_rules("copy", limit=bad)

    def test_search_portable_fallback_returns_ranked_matches(self):
        self.repo.fts5 = False
        rows = self.repo.search_rules("copy token replacement", limit=3)
        self.assertTrue(rows)
        self.assertLessEqual(len(rows), 3)
        self.assertEqual(rows, self.repo.search_rules("copy token replacement", limit=3))

    def test_review_exact_ids_first_and_context_provenance(self):
        packet = self.repo.review(("Trial Grove", "Missing", "Twin Face"),
                                  "603.1a", rule_ids=("603.1a",), limit=12)
        self.assertEqual(packet["status"], "review_required")
        self.assertEqual(packet["source_revision"], self.repo.source_revision)
        self.assertEqual(packet["data_versions"], self.repo.versions)
        self.assertEqual(packet["missing"], ["Missing"])
        self.assertEqual({r["oracle_id"] for r in packet["ambiguous_imports"]["Twin Face"]},
                         {uid(3), uid(4)})
        self.assertEqual([r["oracle_id"] for r in packet["cards"]], [uid(1)])
        self.assertEqual(packet["rules"][0]["rule_id"], "603.1a")
        retrieved = {r["rule_id"]: r["retrieval_reasons"] for r in packet["rules"]}
        self.assertIn("explicit", retrieved["603.1a"])
        self.assertIn("parent_of:603.1a", retrieved["603.1"])
        self.assertIn("referenced_by:603.1a", retrieved["614.1"])
        self.assertLessEqual(len(packet["rules"]), packet["rule_limit"])
        self.assertTrue(packet["limitations"])

    def test_review_deduplicates_aliases_unknowns_and_budget(self):
        packet = self.repo.review(("Other Hall", "Twin Face // Other Hall", "Trial Grove",
                                   "Other Hall", "Unknown card"),
                                  "603.1a and 999.1", limit=3)
        self.assertEqual([r["oracle_id"] for r in packet["cards"]], [uid(4), uid(1)])
        self.assertEqual(packet["missing"], ["Unknown card"])
        self.assertEqual(packet["missing_rule_ids"], ["999.1"])
        self.assertLessEqual(len(packet["rules"]), 3)
        self.assertEqual(packet["rules"][0]["rule_id"], "603.1a")
        with self.assertRaises(ValueError):
            self.repo.review((), "", rule_ids=("603.1", "603.1a"), limit=1)
        with self.assertRaises(ValueError):
            self.repo.review((), "", limit=0)

    def test_snapshot_version_changes_when_inputs_change(self):
        old_revision = self.repo.source_revision
        self.assertTrue(self.repo.versions)
        self.assertEqual(len(self.repo.versions), 3)
        self.rulings[0]["comment"] = "Synthetic later ruling changed."
        self.write_sources()
        changed_path = self.root / "changed.sqlite3"
        build_database(self.cards_path, self.rulings_path, self.rules_path, changed_path)
        changed = KnowledgeRepository(changed_path)
        self.assertNotEqual(changed.source_revision, old_revision)
        self.assertEqual(self.repo.source_revision, old_revision)
        self.assertNotEqual(self.repo.card("Trial Grove")["rulings"],
                            changed.card("Trial Grove")["rulings"])

    def test_metadata_catalog_is_full_names_only_and_uses_combined_provider(self):
        catalog = self.repo.metadata_catalog(("Trial Grove", "Trial Sovereign", "Other Hall",
                                             "Twin Face", "Shared Name", "Absent"))
        definition = catalog.resolve("Trial Sovereign")
        self.assertEqual(definition.coverage, Coverage.METADATA_ONLY)
        self.assertEqual(definition.power, "2")
        self.assertEqual(definition.source_revision, self.repo.source_revision)
        for name in ("Other Hall", "Twin Face", "Shared Name", "Absent"):
            with self.assertRaises(ValueError):
                catalog.resolve(name)
        review = catalog.review_context(("Trial Grove", "Absent"), "Review 614.1.")
        self.assertEqual(review["data_versions"], self.repo.versions)
        self.assertEqual(review["rules"][0]["rule_id"], "614.1")
        self.assertEqual(review["missing"], ["Absent"])
        self.assertEqual(len(review["cards"][0]["rulings"]), 2)

    def test_engine_preflight_rejects_unimplemented_cards_with_combined_evidence(self):
        deck = Deck(("Trial Grove",) * 99, ("Trial Sovereign",), ())
        catalog = self.repo.metadata_catalog(("Trial Grove", "Trial Sovereign"))
        with self.assertRaises(UnsupportedCardError) as cm:
            Game(deck, catalog, {}, 42)
        review = cm.exception.review
        self.assertEqual(review["status"], "review_required")
        self.assertEqual(review["source_revision"], self.repo.source_revision)
        self.assertEqual(review["data_versions"], self.repo.versions)
        self.assertEqual({r["oracle_id"] for r in review["cards"]}, {uid(1), uid(2)})
        self.assertTrue(review["rules"])
        grove = next(r for r in review["cards"] if r["oracle_id"] == uid(1))
        self.assertEqual(len(grove["rulings"]), 2)


if __name__ == "__main__":
    unittest.main()
