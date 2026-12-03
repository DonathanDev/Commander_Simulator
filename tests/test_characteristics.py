"""Regression tests for the bounded continuous-creature calculations."""
from types import SimpleNamespace
import unittest

from commander_simulator.cards import CardDefinition, Coverage
from commander_simulator.characteristics import (
    AnthemSpec, EffectiveCreature, battlefield_characteristics,
    creature_characteristics,
)
from commander_simulator.game_state import Zone


def definition(card_id, *, types=("Creature",), subtypes=(), power="2", toughness="2"):
    return CardDefinition(
        card_id, card_id, "{1}", types, (), (), "test", Coverage.SUPPORTED,
        subtypes=subtypes, power=power, toughness=toughness,
    )


def behavior(anthems=(), **keywords):
    return SimpleNamespace(
        anthems=anthems,
        **{k: keywords.get(k, False) for k in ("haste", "vigilance", "lifelink", "indestructible")},
    )


class Fixture:
    """Isolated game-shaped fixture, independent of turn/state mutation machinery."""
    def __init__(self):
        self.definitions = {}
        self.behaviors = {}
        self.state = SimpleNamespace(
            definition=self.definitions.__getitem__,
            zones={Zone.BATTLEFIELD: []},
            permanents={},
        )

    def add(self, instance, definition, authored_behavior=None, plus=0, minus=0):
        self.definitions[instance] = definition
        self.behaviors[instance] = authored_behavior or behavior()
        self.state.zones[Zone.BATTLEFIELD].append(instance)
        self.state.permanents[instance] = SimpleNamespace(
            plus_counters=plus, minus_counters=minus,
        )

    def behavior(self, instance):
        return self.behaviors[instance]

    def leave(self, instance):
        self.state.zones[Zone.BATTLEFIELD].remove(instance)
        del self.state.permanents[instance]


class CharacteristicTests(unittest.TestCase):
    def test_additive_anthems_and_counters_without_mutating_metadata(self):
        game = Fixture()
        creature = definition("beast", power="3", toughness="4")
        source = definition("anthem", types=("Enchantment",), power=None, toughness=None)
        game.add("beast", creature, plus=3, minus=1)
        game.add("anthem-a", source, behavior((AnthemSpec(1, 2),)))
        game.add("anthem-b", source, behavior((AnthemSpec(1, 2), AnthemSpec(-2, -1))))
        expected = EffectiveCreature(5, 9, frozenset())
        self.assertEqual(creature_characteristics(game, "beast"), expected)
        self.assertEqual(battlefield_characteristics(game), {"beast": expected})
        self.assertEqual((creature.power, creature.toughness), ("3", "4"))
        self.assertEqual(game.state.permanents["beast"].plus_counters, 3)

    def test_type_subtype_and_other_filter(self):
        game = Fixture()
        source = definition("zombie", types=("Enchantment", "Creature"), subtypes=("Zombie",))
        other = definition("human", subtypes=("Human",))
        zombie = definition("plain-zombie", subtypes=("Zombie",))
        grant = AnthemSpec(2, 3, subject_type="Enchantment", subject_subtype="Zombie", other_only=True)
        game.add("a", source, behavior((grant,)))
        game.add("b", source, behavior((grant,)))
        game.add("human", other)
        game.add("nonenchantment zombie", zombie)
        result = battlefield_characteristics(game)
        self.assertEqual((result["a"].power, result["a"].toughness), (4, 5))
        self.assertEqual(result["a"], result["b"])
        self.assertEqual(result["human"].power, 2)
        self.assertEqual(result["nonenchantment zombie"].power, 2)

    def test_duplicate_other_anthems_exclude_all_owned_copies(self):
        game = Fixture()
        creature = definition("lord")
        other = AnthemSpec(1, 1, other_only=True)
        game.add("lord-a", creature, behavior((other, other)))
        game.add("lord-b", creature, behavior((other,)))
        game.add("creature", creature)
        power = {i: v.power for i, v in battlefield_characteristics(game).items()}
        self.assertEqual(power, {"lord-a": 3, "lord-b": 4, "creature": 5})

    def test_intrinsic_and_granted_keywords_removed_dynamically(self):
        game = Fixture()
        creature = definition("beast")
        anthem = definition("anthem", types=("Artifact",), power=None, toughness=None)
        game.add("beast", creature, behavior(haste=True))
        game.add("ant-1", anthem, behavior((AnthemSpec(1, 1, keywords=("haste", "lifelink")),)))
        game.add("ant-2", anthem, behavior((AnthemSpec(keywords=("lifelink", "vigilance", "indestructible")),)))
        self.assertEqual(creature_characteristics(game, "beast").keywords,
                         frozenset({"haste", "lifelink", "vigilance", "indestructible"}))
        game.leave("ant-1")
        self.assertEqual(creature_characteristics(game, "beast"),
                         EffectiveCreature(2, 2, frozenset({"haste", "lifelink", "vigilance", "indestructible"})))
        game.leave("ant-2")
        self.assertEqual(creature_characteristics(game, "beast"),
                         EffectiveCreature(2, 2, frozenset({"haste"})))

    def test_unknown_power_and_toughness_never_become_fixed(self):
        game = Fixture()
        creature = definition("variable", power="*", toughness="3")
        unknown = definition("unknown", power=None, toughness=None)
        anthem = definition("anthem", types=("Enchantment",))
        game.add("variable", creature, plus=2)
        game.add("unknown", unknown)
        game.add("anthem", anthem, behavior((AnthemSpec(2, 2),)))
        result = battlefield_characteristics(game)
        self.assertEqual(result["variable"], EffectiveCreature(None, 7, frozenset()))
        self.assertEqual(result["unknown"], EffectiveCreature(None, None, frozenset()))
        with self.assertRaises(ValueError):
            creature_characteristics(game, "anthem")

    def test_keyword_other_filter_without_other_sources(self):
        game = Fixture()
        creature = definition("beast")
        spec = AnthemSpec(other_only=True, keywords=("lifelink",))
        game.add("source", creature, behavior((spec,)))
        game.add("other", creature)
        self.assertEqual(creature_characteristics(game, "source").keywords, frozenset())
        self.assertEqual(creature_characteristics(game, "other").keywords, frozenset({"lifelink"}))

    def test_large_group_static_calculation(self):
        game = Fixture()
        creature = definition("zombie", subtypes=("Zombie",), power="3", toughness="3")
        common = behavior((AnthemSpec(1, 2, other_only=True),))
        for i in range(2048):
            game.add(str(i), creature, common)
        result = battlefield_characteristics(game)
        self.assertEqual(len(result), 2048)
        self.assertEqual(set(result.values()), {EffectiveCreature(2050, 4097, frozenset())})

    def test_anthem_validation(self):
        for kwargs in (
            {"power": True}, {"toughness": 1.5}, {"subject_type": ""},
            {"subject_subtype": ""}, {"other_only": 1}, {"keywords": ("unsupported",)},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                AnthemSpec(**kwargs)


if __name__ == "__main__":
    unittest.main()
