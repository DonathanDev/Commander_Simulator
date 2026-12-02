"""Bounded additive creature characteristics; no changes to copiable values.

Supports fixed P/T, +1/+1 and -1/-1 counters, constant additive anthems,
and a small set of positive keyword grants. Other layers, dependencies,
set-P/T effects, ability removal and variable P/T are not modeled.
"""
from collections import Counter
from dataclasses import dataclass
import re


KEYWORDS = ("haste", "vigilance", "lifelink", "indestructible")


@dataclass(frozen=True)
class AnthemSpec:
    power: int = 0
    toughness: int = 0
    subject_type: str = "Creature"
    subject_subtype: str | None = None
    other_only: bool = False
    keywords: tuple[str, ...] = ()

    def __post_init__(self):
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


def _anthem_counts(game, battlefield) -> Counter:
    counts = Counter()
    for source_id in battlefield:
        counts.update(game.behavior(source_id).anthems)
    return counts


def _anthem_adjustments(definition, own_other, counts):
    """Calculate aggregate bonuses, excluding the subject's own 'other' effects."""
    power = toughness = 0
    keywords = set()
    for anthem, count in counts.items():
        if anthem.subject_type not in definition.types:
            continue
        if anthem.subject_subtype is not None and anthem.subject_subtype not in definition.subtypes:
            continue
        if anthem.other_only:
            count -= own_other[anthem]
        if not count:
            continue
        power += count * anthem.power
        toughness += count * anthem.toughness
        keywords.update(anthem.keywords)
    return power, toughness, frozenset(keywords)


def _creature(game, instance_id, counts, cached_adjustments):
    definition = game.state.definition(instance_id)
    behavior = game.behavior(instance_id)
    permanent = game.state.permanents[instance_id]
    own_other = tuple(anthem for anthem in behavior.anthems if anthem.other_only)
    # Hundreds or thousands of equal token copies share one calculation.
    # Counters and intrinsic keywords are applied per instance afterwards.
    key = (definition.types, definition.subtypes, own_other)
    if key not in cached_adjustments:
        cached_adjustments[key] = _anthem_adjustments(
            definition, Counter(own_other), counts
        )
    power_bonus, toughness_bonus, granted_keywords = cached_adjustments[key]
    base_power = _fixed_pt(definition.power)
    base_toughness = _fixed_pt(definition.toughness)
    counters = permanent.plus_counters - permanent.minus_counters
    intrinsic_keywords = frozenset(k for k in KEYWORDS if getattr(behavior, k))
    return EffectiveCreature(
        power=None if base_power is None else base_power + power_bonus + counters,
        toughness=None if base_toughness is None else base_toughness + toughness_bonus + counters,
        keywords=intrinsic_keywords | granted_keywords,
    )


def creature_characteristics(game, instance_id: str) -> EffectiveCreature:
    """Return the supported effective values of one battlefield creature."""
    if instance_id not in game.state.permanents or "Creature" not in game.state.definition(instance_id).types:
        raise ValueError("Effective creature characteristics require a battlefield creature")
    counts = _anthem_counts(game, _battlefield(game))
    return _creature(game, instance_id, counts, {})


def battlefield_characteristics(game) -> dict[str, EffectiveCreature]:
    """Return supported effective values for every creature in battlefield order."""
    battlefield = _battlefield(game)
    counts = _anthem_counts(game, battlefield)
    cached_adjustments = {}
    return {
        instance_id: _creature(game, instance_id, counts, cached_adjustments)
        for instance_id in battlefield
        if "Creature" in game.state.definition(instance_id).types
    }
