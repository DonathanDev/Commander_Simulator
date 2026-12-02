import tempfile
import unittest
from pathlib import Path

from commander_simulator.knowledge.rule_parser import parse_rulebook


FIXTURE = """Magic: The Gathering Comprehensive Rules

These rules are effective as of November 6, 2026.

Contents

1. Game Concepts
100. General
2. Parts of a Card
200. General
Glossary
Credits

1. Game Concepts

100. General

100.1. First real rule. See rules 100.1a–c and 200.1.
Example: a multiline continuation.

More text here.

100.1a The first lettered subrule. See rule 100.1aa.

100.1b Second detail. References 100.1a and 999.99z.

100.1c Third detail. See section 2.

100.1aa Exact two-letter subrule. See rule 100.

100.2.
Definition begins on the following line.
See rules 100.1–2.

2. Parts of a Card

200. General

200.1. This is a different chapter. See rule 100.1a.

Glossary

Ability
1. An ability definition.
2. Second line of a numbered definition. See rule 100.2.

Land
A second definition.

Credits

This is not a glossary term.
These rules are effective as of November 6, 2026.
"""


class RuleParserTests(unittest.TestCase):
    def _parse(self, content):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "MagicCompRules.txt"
            p.write_bytes(content.encode("utf-8-sig"))
            return parse_rulebook(p)

    def test_actual_body_not_contents_and_exact_hierarchy(self):
        data = self._parse(FIXTURE.replace("\n", "\r\n"))
        self.assertEqual(data["effective_date"], "2026-11-06")
        self.assertEqual(len(data["rules"]), 11)
        by_id = {row["rule_id"]: row for row in data["rules"]}
        self.assertEqual(len(by_id), len(data["rules"]))
        self.assertEqual(by_id["1"]["kind"], "chapter")
        self.assertIsNone(by_id["1"]["parent_id"])
        self.assertEqual(by_id["100"]["kind"], "section")
        self.assertEqual(by_id["100"]["parent_id"], "1")
        self.assertEqual(by_id["100.1"]["kind"], "rule")
        self.assertEqual(by_id["100.1"]["parent_id"], "100")
        self.assertEqual(by_id["100.1aa"]["parent_id"], "100.1")
        self.assertEqual(by_id["100.1aa"]["kind"], "subrule")

    def test_multiline_text_and_glossary(self):
        data = self._parse(FIXTURE)
        by_id = {row["rule_id"]: row for row in data["rules"]}
        self.assertIn("Example: a multiline continuation.\n\nMore text here.", by_id["100.1"]["text"])
        self.assertTrue(by_id["100.2"]["text"].startswith("Definition begins"))
        self.assertEqual(data["glossary"], [
            {"term": "Ability", "definition": "1. An ability definition.\n2. Second line of a numbered definition. See rule 100.2."},
            {"term": "Land", "definition": "A second definition."},
        ])

    def test_crossrefs_exact_expansion_and_deduplication(self):
        pairs = set(self._parse(FIXTURE)["references"])
        self.assertTrue({("100.1", item) for item in ("100.1a", "100.1b", "100.1c", "200.1")} <= pairs)
        self.assertIn(("100.1a", "100.1aa"), pairs)
        self.assertNotIn(("100.1a", "100.1a"), pairs)
        self.assertIn(("100.1aa", "100"), pairs)
        self.assertIn(("100.1c", "2"), pairs)
        self.assertIn(("100.2", "100.1"), pairs)
        self.assertNotIn(("100.2", "2"), pairs)
        self.assertNotIn(("100.1b", "999.99z"), pairs)
        refs = self._parse(FIXTURE)["references"]
        self.assertEqual(len(refs), len(set(refs)))

    def test_standalone_body_without_contents(self):
        data = self._parse("These rules are effective as of 2026-11-06.\n"
                           "1. Game Concepts\n100. General\n100.1. One rule.\n")
        self.assertEqual(len(data["rules"]), 3)
        self.assertEqual(data["glossary"], [])

    def test_duplicate_body_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Duplicate rule identifier"):
            self._parse(FIXTURE.replace("100.2.\nDefinition", "100.1.\nDefinition"))

    def test_missing_effective_date_rejected(self):
        with self.assertRaisesRegex(ValueError, "date not found"):
            self._parse(FIXTURE.replace("These rules are effective as of November 6, 2026.", ""))


if __name__ == "__main__":
    unittest.main()
