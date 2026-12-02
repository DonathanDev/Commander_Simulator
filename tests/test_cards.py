from pathlib import Path
import unittest
from commander_simulator.cards import CardCatalog, Coverage

class CardTests(unittest.TestCase):
    def setUp(self):
        self.catalog = CardCatalog.from_file(Path(__file__).resolve().parents[1] / "examples/synthetic-cards.json")

    def test_metadata_and_cost(self):
        card = self.catalog.resolve("threefold artisan")
        self.assertEqual(card.fixed_cost().total, 5)
        self.assertEqual(card.coverage, Coverage.METADATA_ONLY)
        self.assertFalse(card.is_land)

    def test_land_no_spell_cost(self):
        land = self.catalog.resolve("Workshop Grove")
        self.assertTrue(land.is_land)
        with self.assertRaises(ValueError):
            land.fixed_cost()

    def test_unknown_and_coverage(self):
        self.assertEqual(self.catalog.audit(("Threefold Artisan", "Missing")),
                         {"Missing": "unknown", "Threefold Artisan": "metadata_only"})
        with self.assertRaises(ValueError):
            self.catalog.resolve("Missing")

if __name__ == "__main__":
    unittest.main()
