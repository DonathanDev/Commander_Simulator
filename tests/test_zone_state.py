"""Zone identity, token lifetime, and object conservation regressions."""
import unittest

from commander_simulator.behaviors import TokenSpec
from commander_simulator.cards import CardDefinition, Coverage
from commander_simulator.game_state import CardInstance, GameState, Zone


CREATURE = CardDefinition("fixture-creature", "Test Creature", "{G}", ("Creature",),
                          ("G",), (), "fixture-revision", Coverage.SUPPORTED)
TOKEN_SPEC = TokenSpec("Test Token", ("Creature",), ("G",), 1, 1)
TOKEN_DEF = CardDefinition("fixture-token", TOKEN_SPEC.name, None, TOKEN_SPEC.types, (), (),
                           "fixture-revision", Coverage.SUPPORTED)


def make_state() -> GameState:
    cards = {
        "commander": CardInstance("commander", CREATURE),
        "card": CardInstance("card", CREATURE),
    }
    zones: dict[Zone, list[str]] = {zone: [] for zone in Zone}
    zones[Zone.COMMAND].append("commander")
    zones[Zone.HAND].append("card")
    return GameState(cards, zones, "commander")


def token(instance_id: str) -> CardInstance:
    return CardInstance(instance_id, TOKEN_DEF, is_token=True, token_spec=TOKEN_SPEC)


class ZoneStateTests(unittest.TestCase):
    def test_initial_and_returned_card_zone_versions(self):
        s = make_state()
        self.assertEqual(s.zone_versions, {"commander": 0, "card": 0})

        s.turn = 2
        s.move("card", Zone.HAND, Zone.BATTLEFIELD, tapped=True)
        first = s.permanents["card"]
        first.tapped = True
        self.assertEqual(s.zone_versions["card"], 1)

        s.move("card", Zone.BATTLEFIELD, Zone.GRAVEYARD)
        self.assertEqual(s.zone_versions["card"], 2)
        self.assertNotIn("card", s.permanents)

        s.turn = 4
        s.move("card", Zone.GRAVEYARD, Zone.BATTLEFIELD)
        self.assertEqual(s.zone_versions["card"], 3)
        self.assertIsNot(first, s.permanents["card"])
        self.assertEqual(s.permanents["card"].entered_turn, 4)
        self.assertFalse(s.permanents["card"].tapped)
        self.assertEqual(s.zone_versions["commander"], 0)
        s.assert_invariants()

    def test_invalid_move_does_not_advance_version(self):
        s = make_state()
        with self.assertRaises(ValueError):
            s.move("card", Zone.GRAVEYARD, Zone.BATTLEFIELD)
        with self.assertRaises(ValueError):
            s.move("card", Zone.HAND, Zone.HAND)
        self.assertEqual(s.zone_versions["card"], 0)
        self.assertIn("card", s.zones[Zone.HAND])
        s.assert_invariants()

    def test_token_departure_and_cessation_all_supported_zones(self):
        s = make_state()
        destinations = (Zone.GRAVEYARD, Zone.EXILE, Zone.HAND, Zone.LIBRARY)
        departed = tuple(token(f"token-{i}") for i in range(len(destinations)))
        remaining = token("remaining")
        s.add_tokens(departed + (remaining,), tapped=True)
        for c, destination in zip(departed, destinations):
            i = c.instance_id
            self.assertEqual(s.zone_versions[i], 0)
            s.move(i, Zone.BATTLEFIELD, destination)
            self.assertEqual(s.zone_versions[i], 1)
            self.assertIn(i, s.zones[destination])
            self.assertNotIn(i, s.permanents)
            self.assertNotIn(i, s.ceased_tokens)
            s.assert_invariants()

        ids = {c.instance_id for c in departed}
        ceased = s.cease_tokens()
        self.assertEqual(set(ceased), ids)
        self.assertEqual(len(ceased), len(ids))
        self.assertEqual(s.ceased_tokens, ids)
        self.assertEqual(set(s.permanents), {remaining.instance_id})
        self.assertEqual(s.zones[Zone.HAND], ["card"])
        for c in departed:
            i = c.instance_id
            self.assertEqual(s.cards[i], c)
            self.assertEqual(s.definition(i), TOKEN_DEF)
            self.assertEqual(s.zone_versions[i], 1)
            self.assertFalse(any(i in zone for zone in s.zones.values()))
        self.assertEqual(s.cease_tokens(), ())
        s.assert_invariants()

    def test_token_cannot_move_again_even_before_cessation(self):
        s = make_state()
        i = "departed"
        s.add_tokens((token(i),))
        s.move(i, Zone.BATTLEFIELD, Zone.EXILE)
        for destination in (Zone.BATTLEFIELD, Zone.GRAVEYARD, Zone.HAND, Zone.LIBRARY):
            with self.assertRaises(ValueError):
                s.move(i, Zone.EXILE, destination)
        self.assertEqual(s.zone_versions[i], 1)
        self.assertEqual(s.zones[Zone.EXILE], [i])
        self.assertEqual(s.cease_tokens(), (i,))

        with self.assertRaises(ValueError):
            s.move(i, Zone.EXILE, Zone.BATTLEFIELD)
        with self.assertRaises(ValueError):
            s.add_tokens((token(i),))
        s.assert_invariants()

    def test_token_unsupported_destinations_do_not_mutate(self):
        s = make_state()
        i = "active"
        s.add_tokens((token(i),))
        for destination in (Zone.COMMAND, Zone.RESOLVING):
            with self.assertRaises(ValueError):
                s.move(i, Zone.BATTLEFIELD, destination)
        self.assertEqual(s.zone_versions[i], 0)
        self.assertIn(i, s.zones[Zone.BATTLEFIELD])
        self.assertIn(i, s.permanents)
        s.assert_invariants()

    def test_invariants_detect_illegal_cessation_and_duplicate_membership(self):
        s = make_state()
        s.ceased_tokens.add("card")
        with self.assertRaises(AssertionError):
            s.assert_invariants()
        s.ceased_tokens.clear()
        s.zones[Zone.EXILE].append("card")
        with self.assertRaises(AssertionError):
            s.assert_invariants()

    def test_invariants_detect_missing_or_invalid_zone_versions(self):
        s = make_state()
        del s.zone_versions["card"]
        with self.assertRaises(AssertionError):
            s.assert_invariants()
        s.zone_versions["card"] = -1
        with self.assertRaises(AssertionError):
            s.assert_invariants()

if __name__ == "__main__":
    unittest.main()
