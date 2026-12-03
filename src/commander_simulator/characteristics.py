"""Bounded type, ability and power/toughness layers.

Only authored type additions, characteristic-defining subtype counts,
mana-value base P/T setting, additive anthems and counters are supported.
Copiable definitions are never mutated. General timestamps, dependencies,
ability removal, and arbitrary continuous effects remain out of scope.
"""
from collections import Counter
from dataclasses import dataclass
import re


KEYWORDS = ("haste", "vigilance", "lifelink", "indestructible", "flying", "menace", "deathtouch", "trample", "shroud", "hexproof")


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
class TemporaryAnimation:
    timestamp: int
    power: int
    toughness: int
    subtypes: tuple[str, ...]
    supertypes: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()

    def __post_init__(self):
        if (type(self.timestamp) is not int or self.timestamp < 1
                or type(self.power) is not int or type(self.toughness) is not int
                or not set(self.keywords) <= set(KEYWORDS)):
            raise ValueError("Invalid temporary animation")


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
    return {i: tuple(dict.fromkeys((*d.types, "Creature")))
            if _animated(d, i, sources) or getattr(game.state.permanents[i], "temporary_animation", None) else d.types
            for i in battlefield for d in (game.state.definition(i),)}


def battlefield_subtypes(game) -> dict[str, tuple[str, ...]]:
    return {i: tuple(dict.fromkeys((*game.state.definition(i).subtypes, *(
                a.subtypes if (a := getattr(game.state.permanents[i], "temporary_animation", None)) else ()))))
            for i in _battlefield(game)}


def battlefield_supertypes(game) -> dict[str, tuple[str, ...]]:
    return {i: tuple(dict.fromkeys((*game.state.definition(i).supertypes, *(
                a.supertypes if (a := getattr(game.state.permanents[i], "temporary_animation", None)) else ()))))
            for i in _battlefield(game)}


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


def _extra_keyword_grants(game, types):
    """Authored all-permanent protection and equipment grants (layer 6)."""
    s = game.state
    shroud = sum(game.behavior(i).shroud_other_enchantments for i in types)
    enchanted_shroud = any(game.behavior(i).shroud_enchanted_creatures for i in types)
    hexproof = sum(game.behavior(i).hexproof_other_permanents for i in types)
    grants = {}
    if shroud or hexproof:
        for i, t in types.items():
            b = game.behavior(i)
            if "Enchantment" in t and shroud > int(b.shroud_other_enchantments):
                grants.setdefault(i,set()).add("shroud")
            if hexproof > int(b.hexproof_other_permanents):
                grants.setdefault(i,set()).add("hexproof")
    for i,p in s.permanents.items():
        if getattr(p, "whip_reanimated", False):
            grants.setdefault(i, set()).add("haste")
        b=game.behavior(i)
        target=p.attached_to
        if (target not in types or "Creature" not in types[target]
                or s.zone_versions[target]!=p.attached_to_version):
            continue
        if enchanted_shroud and b.land_aura is not None:
            grants.setdefault(target,set()).add("shroud")
        if b.equipment_keywords and target != i and "Creature" not in types[i]:
            grants.setdefault(target,set()).update(b.equipment_keywords)
    return grants


def battlefield_keywords(game, *, stats=None) -> dict[str, frozenset[str]]:
    """Effective keywords for every permanent, including noncreatures."""
    types = battlefield_types(game)
    stats = battlefield_characteristics(game) if stats is None else stats
    extra = _extra_keyword_grants(game, types)
    result = {}
    for i,t in types.items():
        if i in stats:
            result[i]=stats[i].keywords
            continue
        b, p = game.behavior(i),game.state.permanents[i]
        result[i] = (frozenset(k for k in KEYWORDS if getattr(b,k,False))
                     | frozenset(p.temporary_keywords) | frozenset(extra.get(i,())))
    return result


def battlefield_characteristics(game) -> dict[str, EffectiveCreature]:
    """Layers 4, 6, 7a, 7b and 7c for the authored subset."""
    battlefield = _battlefield(game)
    enchantments = _enchantment_count(game, battlefield)
    animated_sources = _animation_sources(game, battlefield, enchantments)
    types = battlefield_types(game)
    extra_keywords = _extra_keyword_grants(game, types)
    source_anthems = {i: _source_anthems(game, i, enchantments) for i in battlefield}
    counts = Counter()
    for weights in source_anthems.values():
        counts.update(weights)
    subtypes = battlefield_subtypes(game)
    subtype_counts = Counter(t for i in battlefield for t in subtypes[i])
    # Latest active static setter excluding the subject; all Starfields use
    # the same value, so only the two latest timestamps are needed.
    latest_sources = sorted(animated_sources, key=lambda i: (
        getattr(game.state.permanents[i], "entered_timestamp", 0), i), reverse=True)[:2]
    cached_adjustments = {}
    result = {}
    for i in battlefield:
        if "Creature" not in types[i]:
            continue
        definition = game.state.definition(i)
        behavior = game.behavior(i)
        permanent = game.state.permanents[i]
        own_other = Counter({a: n for a, n in source_anthems[i].items() if a.other_only})
        key = (types[i], subtypes[i], frozenset(own_other.items()))
        if key not in cached_adjustments:
            cached_adjustments[key] = _anthem_adjustments(types[i], subtypes[i], own_other, counts)
        bonus_p, bonus_t, grants = cached_adjustments[key]
        # Layer 7a: characteristic-defining abilities. Layer 7b:
        # Starfield overrides even an existing creature's base values.
        count_subtype = getattr(behavior, "pt_count_subtype", None)
        base_p = subtype_counts[count_subtype] if count_subtype else _fixed_pt(definition.power)
        base_t = subtype_counts[count_subtype] if count_subtype else _fixed_pt(definition.toughness)
        temp = getattr(permanent, "temporary_animation", None)
        static_timestamp = -1
        if _animated(definition, i, animated_sources):
            base_p = base_t = definition.fixed_cost().total if definition.mana_cost is not None else 0
            static_timestamp = next(getattr(game.state.permanents[j], "entered_timestamp", 0)
                                    for j in latest_sources if j != i)
        if temp and temp.timestamp > static_timestamp:
            base_p, base_t = temp.power, temp.toughness
        # Layer 7c: additive effects and counters. Layer 6 grants currently
        # only add keywords, so they commute with one another.
        counters = permanent.plus_counters - permanent.minus_counters
        intrinsic = frozenset(k for k in KEYWORDS if getattr(behavior, k, False))
        result[i] = EffectiveCreature(
            None if base_p is None else base_p + bonus_p + counters,
            None if base_t is None else base_t + bonus_t + counters,
            intrinsic | grants | frozenset(extra_keywords.get(i, ())) | frozenset(getattr(permanent, "temporary_keywords", ()))
            | frozenset(temp.keywords if temp else ()))
    return result


def creature_characteristics(game, instance_id: str) -> EffectiveCreature:
    """Return the supported effective values of one battlefield creature."""
    stats = battlefield_characteristics(game)
    if instance_id not in stats:
        raise ValueError("Effective creature characteristics require a battlefield creature")
    return stats[instance_id]
