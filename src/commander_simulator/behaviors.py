"""Explicit, bounded behavior primitives for curated goldfish fixtures."""
from dataclasses import dataclass
from .mana import ManaSource, Vector, SYMBOLS
from .characteristics import AnthemSpec

@dataclass(frozen=True)
class TokenSpec:
    name: str
    types: tuple[str, ...]
    colors: tuple[str, ...] = ()
    power: int | None = None
    toughness: int | None = None
    subtypes: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.name.strip() or not self.types or not set(self.types) <= {"Creature", "Artifact", "Enchantment"}:
            raise ValueError("Unsupported token characteristics")
        if any(c not in SYMBOLS[:5] for c in self.colors):
            raise ValueError("Invalid token colors")
        if "Creature" in self.types:
            if type(self.power) is not int or type(self.toughness) is not int or self.toughness <= 0:
                raise ValueError("Only fixed positive-toughness creature tokens supported")
        elif self.power is not None or self.toughness is not None:
            raise ValueError("Noncreature token cannot have power/toughness")

TARGETED_EFFECTS = frozenset({"exile_enchantment_copy", "return_graveyard_hand"})

@dataclass(frozen=True)
class EffectSpec:
    effect: str
    amount: int = 1
    token: TokenSpec | None = None

    def __post_init__(self):
        if self.effect not in ("draw", "gain_life", "create_token", "populate", "mill",
                               "discard", "return_graveyard_hand", "exile_enchantment_copy",
                               "copy_subject", "add_plus_counters", "add_minus_counters"):
            raise ValueError("Unsupported effect")
        if type(self.amount) is not int or not 1 <= self.amount <= 10:
            raise ValueError("Invalid effect amount")
        if (self.effect == "create_token") != (self.token is not None):
            raise ValueError("Token template required only for create_token")
        if self.effect in TARGETED_EFFECTS | {"populate", "copy_subject"} and self.amount != 1:
            raise ValueError("Single-object effect requires amount 1")

@dataclass(frozen=True)
class TriggerSpec:
    event: str
    effect: str
    subject_type: str | None = None
    amount: int = 1
    token: TokenSpec | None = None
    other_only: bool = False
    nontoken_only: bool = False
    then: tuple[EffectSpec, ...] = ()
    optional: bool = False
    once_each_turn: bool = False

    def __post_init__(self):
        if any(type(x) is not bool for x in (self.other_only, self.nontoken_only,
                                              self.optional, self.once_each_turn)):
            raise ValueError("Trigger flags must be boolean")
        if self.event in ("self_enter", "self_attack", "self_dies") and self.other_only:
            raise ValueError("Self-entry trigger cannot exclude itself")
        if self.event not in ("cast", "enter", "self_enter", "attack", "self_attack", "dies", "self_dies"):
            raise ValueError("Unsupported trigger event")
        EffectSpec(self.effect, self.amount, self.token)
        if not isinstance(self.then, tuple) or any(not isinstance(e, EffectSpec) for e in self.then):
            raise ValueError("Invalid compound effect")
        if self.then and (self.effect in TARGETED_EFFECTS | {"copy_subject"}
                          or any(e.effect in TARGETED_EFFECTS | {"copy_subject", "add_plus_counters", "add_minus_counters"} for e in self.then)):
            raise ValueError("Targeted or subject-copy compound effects not implemented")
        if self.effect == "copy_subject" and self.event not in ("enter", "self_enter"):
            raise ValueError("Subject copy requires entrance event")
        if self.once_each_turn and (not self.optional or self.effect != "copy_subject"):
            raise ValueError("Once-per-turn currently supported only for optional subject copy")

    def effects(self) -> tuple[EffectSpec, ...]:
        return (EffectSpec(self.effect, self.amount, self.token),) + self.then

@dataclass(frozen=True)
class Behavior:
    mana_options: tuple[Vector, ...] = ()
    enters_tapped: bool = False
    haste: bool = False
    draw_on_cast_type: str | None = None
    draw_on_enter_type: str | None = None
    draw_on_resolve: int = 0
    draw_on_self_enter: int = 0
    mana_count_type: str | None = None
    mana_count_colors: tuple[str, ...] = ()
    reduce_type: str | None = None
    reduce_generic: int = 0
    triggers: tuple[TriggerSpec, ...] = ()
    token_multiplier: int = 1
    copyable: bool = False
    resolve_effects: tuple[EffectSpec, ...] = ()
    vigilance: bool = False
    lifelink: bool = False
    indestructible: bool = False
    anthems: tuple[AnthemSpec, ...] = ()
    counter_multiplier: int = 1

    def __post_init__(self):
        if any(type(x) is not bool for x in (self.haste, self.vigilance, self.lifelink,
                                              self.indestructible)):
            raise ValueError("Invalid keyword flag")
        if not isinstance(self.anthems, tuple) or any(not isinstance(a, AnthemSpec) for a in self.anthems):
            raise ValueError("Invalid anthem specification")
        if type(self.counter_multiplier) is not int or not 1 <= self.counter_multiplier <= 10:
            raise ValueError("Invalid counter multiplier")
        if (not isinstance(self.resolve_effects, tuple)
                or any(not isinstance(e, EffectSpec) or e.effect in TARGETED_EFFECTS | {"copy_subject", "add_plus_counters", "add_minus_counters"}
                       for e in self.resolve_effects)):
            raise ValueError("Only untargeted resolution effects without a permanent source supported")
        if type(self.copyable) is not bool:
            raise ValueError("Copy safety flag must be boolean")
        if any(not isinstance(a, TriggerSpec) for a in self.triggers):
            raise ValueError("Invalid trigger specification")
        if type(self.token_multiplier) is not int or not 1 <= self.token_multiplier <= 10:
            raise ValueError("Invalid token creation multiplier")
        if bool(self.mana_count_type) != bool(self.mana_count_colors):
            raise ValueError("Count-based mana requires both type and color choices")
        if any(len(c) != 1 or c not in SYMBOLS for c in self.mana_count_colors):
            raise ValueError("Invalid count-based mana symbol")
        if self.mana_options and self.mana_count_type:
            raise ValueError("Use either fixed or count-based mana for a source")
        if type(self.reduce_generic) is not int or not 0 <= self.reduce_generic <= 10:
            raise ValueError("Invalid generic reducer")
        if bool(self.reduce_type) != bool(self.reduce_generic):
            raise ValueError("Reduction needs both a spell type and positive amount")
        if self.mana_options:
            ManaSource("validate", self.mana_options)
        if any(type(n) is not int or not 0 <= n <= 10
               for n in (self.draw_on_resolve, self.draw_on_self_enter)):
            raise ValueError("Draw primitives require 0–10 cards")


    def triggered_abilities(self) -> tuple[TriggerSpec, ...]:
        """Translate legacy draw fields into the same stack-backed primitives."""
        result = list(self.triggers)
        if self.draw_on_cast_type:
            result.append(TriggerSpec("cast", "draw", self.draw_on_cast_type))
        if self.draw_on_enter_type:
            result.append(TriggerSpec("enter", "draw", self.draw_on_enter_type))
        if self.draw_on_self_enter:
            result.append(TriggerSpec("self_enter", "draw", amount=self.draw_on_self_enter))
        return tuple(result)
