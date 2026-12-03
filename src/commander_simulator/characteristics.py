"""Bounded type, ability and power/toughness layers.

Only authored type additions, characteristic-defining subtype counts,
mana-value base P/T setting, additive anthems and counters are supported.
Copiable definitions are never mutated. General timestamps, dependencies,
ability removal, and arbitrary continuous effects remain out of scope.
"""
from collections import Counter
from dataclasses import dataclass
import re


KEYWORDS = ("haste", "vigilance", "lifelink", "indestructible", "flying")


@dataclass(frozen=True)
class AnthemSpec:
    power: int = 0
    toughness: int = 0
    subject_type: str = "Creature"
    subject_subtype: str | None = None
    other_only: bool = False
    keywords: tuple[str, ...] = ()
    minimum_enchantments: int = 0
    counter_name: str | None = None

    def __post_init__(self):
        if type(self.minimum_enchantments) is not int or self.minimum_enchantments < 0:
            raise ValueError("Invalid anthem enchantment threshold")
        if self.counter_name is not None and (not isinstance(self.counter_name, str)
                or not self.counter_name.strip() or self.keywords):
            raise ValueError("Counter-scaled anthem supports additive P/T only")
        if type(self.power) is not int or type(self.toughness) is not int:
            raise ValueError("Anthem adjustments must be integers")
        if not isinstance(self.subject_type, str) or not self.subject_type.strip():
            raise ValueError("Anthem subject type must be nonempty")
        if self.subject_subtype is not None and (
            not isinstance(self.subject_subtype, str) or not self.subject_subtype.strip()
        ):
            raise ValueError("Anthem subject subtype must be nonempty")
        if type(self.other_only) is not bool:
            raise ValueError("Anthem other_only must be boolean")
        if not isinstance(self.keywords, tuple) or any(k not in KEYWORDS for k in self.keywords):
            raise ValueError("Unsupported anthem keyword")
        if len(set(self.keywords)) != len(self.keywords):
            raise ValueError("Repeated anthem keyword")


@dataclass(frozen=True)
class AnimationSpec:
    """Other non-Aura enchantments become creatures with mana-value base P/T."""
    minimum_enchantments: int = 5

    def __post_init__(self):
        if type(self.minimum_enchantments) is not int or self.minimum_enchantments < 1:
            raise ValueError("Invalid animation enchantment threshold")


@dataclass(frozen=True)
class EffectiveCreature:
    power: int | None
    toughness: int | None
    keywords: frozenset[str]


def _fixed_pt(value: str | None) -> int | None:
    if isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value):
        return int(value)
    return None


def _battlefield(game) -> list[str]:
    # Behavior imports AnthemSpec from this module; avoid a top-level
    # dependency on GameState (which in turn imports Behavior).
    from .game_state import Zone
    return game.state.zones[Zone.BATTLEFIELD]


def _enchantment_count(game, battlefield):
    return sum("Enchantment" in game.state.definition(i).types for i in battlefield)


def _animation_sources(game, battlefield, count):
    return frozenset(i for i in battlefield
                     if (spec := getattr(game.behavior(i), "animation", None)) is not None
                     and count >= spec.minimum_enchantments)


def _animated(definition, instance, sources):
    return ("Enchantment" in definition.types and "Aura" not in definition.subtypes
            and bool(len(sources) - (instance in sources)))


def battlefield_types(game) -> dict[str, tuple[str, ...]]:
    """Layer 4: effective types for battlefield objects, not copied values."""
    battlefield = _battlefield(game)
    sources = _animation_sources(game, battlefield, _enchantment_count(game, battlefield))
    return {i: tuple(dict.fromkeys((*d.types, "Creature"))) if _animated(d, i, sources) else d.types
            for i in battlefield for d in (game.state.definition(i),)}


def _source_anthems(game, instance, count):
    weights = Counter()
    for anthem in game.behavior(instance).anthems:
        if count < anthem.minimum_enchantments:
            continue
        weight = (getattr(game.state.permanents[instance], "named_counters", {}).get(anthem.counter_name, 0)
                  if anthem.counter_name else 1)
        if weight:
            weights[anthem] += weight
    return weights


def _anthem_adjustments(types, subtypes, own_other, counts):
    """Calculate aggregate bonuses, excluding the subject's own 'other' effects."""
    power = toughness = 0
    keywords = set()
    for anthem, count in counts.items():
        if anthem.subject_type not in types:
            continue
        if anthem.subject_subtype is not None and anthem.subject_subtype not in subtypes:
            continue
        if anthem.other_only:
            count -= own_other[anthem]
        if not count:
            continue
        power += count * anthem.power
        toughness += count * anthem.toughness
        keywords.update(anthem.keywords)
    return power, toughness, frozenset(keywords)


def battlefield_characteristics(game) -> dict[str, EffectiveCreature]:
    """Layers 4, 6, 7a, 7b and 7c for the authored subset."""
    battlefield = _battlefield(game)
    enchantments = _enchantment_count(game, battlefield)
    animated_sources = _animation_sources(game, battlefield, enchantments)
    types = battlefield_types(game)
    source_anthems = {i: _source_anthems(game, i, enchantments) for i in battlefield}
    counts = Counter()
    for weights in source_anthems.values():
        counts.update(weights)
    subtype_counts = Counter(t for i in battlefield for t in game.state.definition(i).subtypes)
    cached_adjustments = {}
    result = {}
    for i in battlefield:
        if "Creature" not in types[i]:
            continue
        definition = game.state.definition(i)
        behavior = game.behavior(i)
        permanent = game.state.permanents[i]
        own_other = Counter({a: n for a, n in source_anthems[i].items() if a.other_only})
        key = (types[i], definition.subtypes, frozenset(own_other.items()))
        if key not in cached_adjustments:
            cached_adjustments[key] = _anthem_adjustments(types[i], definition.subtypes, own_other, counts)
        bonus_p, bonus_t, grants = cached_adjustments[key]
        # Layer 7a: characteristic-defining abilities. Layer 7b:
        # Starfield overrides even an existing creature's base values.
        count_subtype = getattr(behavior, "pt_count_subtype", None)
        base_p = subtype_counts[count_subtype] if count_subtype else _fixed_pt(definition.power)
        base_t = subtype_counts[count_subtype] if count_subtype else _fixed_pt(definition.toughness)
        if _animated(definition, i, animated_sources):
            base_p = base_t = definition.fixed_cost().total if definition.mana_cost is not None else 0
        # Layer 7c: additive effects and counters. Layer 6 grants currently
        # only add keywords, so they commute with one another.
        counters = permanent.plus_counters - permanent.minus_counters
        intrinsic = frozenset(k for k in KEYWORDS if getattr(behavior, k, False))
        result[i] = EffectiveCreature(
            None if base_p is None else base_p + bonus_p + counters,
            None if base_t is None else base_t + bonus_t + counters,
            intrinsic | grants)
    return result


def creature_characteristics(game, instance_id: str) -> EffectiveCreature:
    """Return the supported effective values of one battlefield creature."""
    stats = battlefield_characteristics(game)
    if instance_id not in stats:
        raise ValueError("Effective creature characteristics require a battlefield creature")
    return stats[instance_id]
