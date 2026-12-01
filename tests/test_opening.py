import unittest
from collections import Counter
from commander_simulator.deck import Deck, parse_deck
from commander_simulator.opening import LandPolicy, opening, batch

class FoundationTests(unittest.TestCase):
    def setUp(self):
        self.deck = Deck(("Island",) * 35 + tuple(f"Spell {i}" for i in range(64)),
                         ("Captain",), ("Alternative",))
        self.lands = frozenset({"Island"})

    def test_import_and_sections(self):
        deck = parse_deck("35 Island\n" + "\n".join(f"1 Spell {i}" for i in range(64))
                          + "\nSideboard:\n1 Alternative\nCommander:\n1 Captain")
        self.assertEqual(deck, self.deck)

    def test_printing_suffix(self):
        deck = parse_deck("99 Island (ABC) 12 *F*\nCommander:\n1 Captain")
        self.assertEqual(deck.main, ("Island",) * 99)

    def test_bad_count(self):
        with self.assertRaises(ValueError):
            parse_deck("98 Island\nCommander:\n1 Captain")

    def test_determinism_and_conservation(self):
        first = opening(self.deck, self.lands, 99)
        self.assertEqual(first, opening(self.deck, self.lands, 99))
        self.assertEqual(Counter(first.hand + first.library), Counter(self.deck.main))
        self.assertNotIn("Captain", first.library + first.hand)
        self.assertNotIn("Alternative", first.library + first.hand)
        self.assertEqual(first.first_draw, first.library[0])

    def test_free_then_paid_mulligan(self):
        trial = opening(self.deck, self.lands, 7,
                        LandPolicy(minimum=0, maximum=0, floor=6))
        self.assertEqual(len(trial.attempts), 3)
        self.assertEqual(len(trial.hand), 6)
        self.assertEqual(len(trial.library), 93)
        self.assertEqual(len(trial.bottomed), 1)
        self.assertEqual(trial.library[-1], trial.bottomed[0])
        self.assertTrue(all(len(h) == 7 for h in trial.attempts))

    def test_swap_pairs_initial_slots(self):
        changed = self.deck.swap("Spell 0", "Alternative")
        a = opening(self.deck, self.lands, 55)
        b = opening(changed, self.lands, 55)
        self.assertEqual(tuple("Alternative" if c == "Spell 0" else c for c in a.hand), b.hand)
        self.assertEqual(tuple("Alternative" if c == "Spell 0" else c for c in a.library), b.library)

    def test_batch(self):
        a = batch(self.deck, self.lands, 100, 2)
        self.assertEqual(a, batch(self.deck, self.lands, 100, 2))
        self.assertEqual(a["deck_land_count"], 35)
        self.assertGreaterEqual(a["final_seven_rate"], a["initial_keep_rate"])

if __name__ == "__main__":
    unittest.main()
