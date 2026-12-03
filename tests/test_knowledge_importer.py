"""Atomic facts import from synthetic JSON-lines and legacy JSON snapshots."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import sqlite3
import unittest

from commander_simulator.knowledge.importer import build_database, iter_records


class KnowledgeImporterTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.cards = root / "oracle-cards-20261202123456.jsonl"
        self.rulings = root / "rulings-20261202120000.jsonl"
        self.rules = root / "comprehensive-rules.txt"
        self.output = root / "facts.sqlite3"
        self.card_rows = [
            {"oracle_id": "o1", "id": "print-z", "name": "Old Fixture",
             "type_line": "Artifact", "oracle_text": "Original wording."},
            {"oracle_id": "o1", "id": "print-a", "name": "Fixture // Hall",
             "layout": "transform", "type_line": "Artifact // Enchantment",
             "image_uris": {"normal": "https://example.invalid/not-imported"},
             "card_faces": [
                 {"name": "Fixture", "type_line": "Artifact", "oracle_text": "Front text.",
                  "image_uris": {"normal": "https://example.invalid/also-not-imported"}},
                 {"name": "Hall", "type_line": "Enchantment", "oracle_text": "backmagic unique"},
             ]},
            {"oracle_id": "o2", "id": "print-b", "name": "Hall",
             "type_line": "Land", "oracle_text": "Another exact name."},
            {"id": "unkeyed-print", "name": "Without Oracle ID", "type_line": "Land"},
        ]
        self.ruling_rows = [
            {"oracle_id": "o1", "source": "wotc", "published_at": "2026-01-01",
             "comment": "A fixture ruling."},
            {"oracle_id": "unmatched", "source": "scryfall", "published_at": "2026-01-02",
             "comment": "This ruling lacks a corresponding card."},
            {"source": "wotc", "published_at": "2026-01-03", "comment": "\u00a0"},
        ]
        self.ruling_rows.append(self.ruling_rows[0].copy())
        self.write_lines(self.cards, self.card_rows)
        self.write_lines(self.rulings, self.ruling_rows)
        self.rules.write_text(
            "These rules are effective as of December 1, 2026.\n\n"
            "1. Game Concepts\n100. General\n100.1. See rule 100.2.\n"
            "100.2. Another fixture.\n\nGlossary\n\nFixture\nA synthetic term.\n\nCredits\n",
            encoding="utf-8",
        )

    def write_lines(self, path, records):
        path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in records) + "\n",
                        encoding="utf-8")

    def build(self):
        return build_database(self.cards, self.rulings, self.rules, self.output)

    def test_joins_aliases_and_preserves_all_rulings(self):
        summary = self.build()
        self.assertEqual(summary["cards_read"], 4)
        self.assertEqual(summary["cards"], 2)
        self.assertEqual(summary["cards_duplicate_oracle_id"], 1)
        self.assertEqual(summary["cards_missing_oracle_id"], 1)
        self.assertEqual(summary["card_faces"], 2)
        self.assertEqual(summary["aliases"], 4)
        self.assertEqual(summary["rulings_read"], 4)
        self.assertEqual(summary["rulings"], 4)
        self.assertEqual(summary["orphan_rulings"], 2)
        self.assertEqual(summary["blank_ruling_comments"], 1)
        self.assertEqual(summary["rules"], 4)
        self.assertEqual(summary["rule_references"], 1)
        self.assertEqual(summary["glossary"], 1)

        with sqlite3.connect(self.output) as db:
            name, encoded = db.execute(
                "SELECT name,record_json FROM cards WHERE oracle_id='o1'"
            ).fetchone()
            record = json.loads(encoded)
            self.assertEqual(name, "Fixture // Hall")
            self.assertEqual(record["id"], "print-a")
            self.assertEqual(record["coverage"], "metadata_only")
            self.assertNotIn("image_uris", record)
            self.assertNotIn("image_uris", record["card_faces"][0])
            self.assertEqual(db.execute(
                "SELECT oracle_id,kind FROM card_aliases WHERE normalized_alias='hall' ORDER BY oracle_id"
            ).fetchall(), [("o1", "face"), ("o2", "full")])
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM rulings WHERE oracle_id='o1'"
            ).fetchone()[0], 2)
            self.assertEqual(db.execute(
                "SELECT comment FROM rulings WHERE oracle_id IS NULL"
            ).fetchone()[0], "\u00a0")
            self.assertEqual(db.execute(
                "SELECT name FROM cards_without_oracle_id"
            ).fetchone()[0], "Without Oracle ID")
            self.assertEqual(db.execute(
                "SELECT source_rule_id,target_rule_id FROM rule_references"
            ).fetchall(), [("100.1", "100.2")])
            if summary["fts5"]:
                self.assertEqual(db.execute(
                    "SELECT oracle_id FROM cards_fts WHERE cards_fts MATCH 'backmagic'"
                ).fetchall(), [("o1",)])

    def test_source_digests_versions_and_repeatability(self):
        first = self.build()
        second = self.build()
        self.assertEqual(first, second)
        self.assertEqual(first["data_versions"]["oracle_cards"]["effective_date"], "2026-12-02")
        self.assertEqual(first["data_versions"]["comprehensive_rules"]["effective_date"], "2026-12-01")
        actual_hash = hashlib.sha256(self.cards.read_bytes()).hexdigest()
        self.assertEqual(first["data_versions"]["oracle_cards"]["sha256"], actual_hash)
        with sqlite3.connect(self.output) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(db.execute(
                "SELECT value FROM metadata WHERE key='source_revision'"
            ).fetchone()[0], first["source_revision"])
            self.assertEqual(json.loads(db.execute(
                "SELECT value FROM metadata WHERE key='import_summary'"
            ).fetchone()[0]), first)

    def test_legacy_array_large_record_and_atomic_replacement(self):
        self.card_rows[0]["oracle_text"] = "x" * 200_000
        self.cards.write_text(json.dumps(self.card_rows), encoding="utf-8-sig")
        self.rulings.write_text(json.dumps(self.ruling_rows, indent=2), encoding="utf-8")
        self.assertEqual(list(iter_records(self.cards)), self.card_rows)
        result = self.build()
        self.assertEqual(result["cards"], 2)
        original_file = self.output.read_bytes()
        # An invalid record after valid rows may fail late, but the previous
        # database must remain intact.
        self.write_lines(self.cards, [self.card_rows[1], {"oracle_id": "bad"}])
        with self.assertRaisesRegex(ValueError, "card record 2"):
            self.build()
        self.assertEqual(self.output.read_bytes(), original_file)
        self.assertFalse(list(self.output.parent.glob("*.tmp")))

    def test_malformed_arrays_and_nonobject_jsonl_rejected(self):
        for text in ('[{"a": 1},]', '[{"a": 1}] trailing', '[{"a": 1}', '{"a": 1}\n[]'):
            self.cards.write_text(text, encoding="utf-8")
            with self.subTest(text=text), self.assertRaises(ValueError):
                list(iter_records(self.cards))

    def test_no_input_overwrite_on_failure(self):
        original = self.cards.read_bytes()
        with self.assertRaisesRegex(ValueError, "must not replace an input"):
            build_database(self.cards, self.rulings, self.rules, self.cards)
        self.assertEqual(self.cards.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
