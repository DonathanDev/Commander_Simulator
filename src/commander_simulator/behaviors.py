"""Explicit, bounded behavior primitives for curated goldfish fixtures."""
from dataclasses import dataclass
from .mana import ManaSource, Vector, SYMBOLS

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

@dataclass(frozen=True)
class TriggerSpec:
    event: str
    effect: str
    subject_type: str | None = None
    amount: int = 1
    token: TokenSpec | None = None
    other_only: bool = False
    nontoken_only: bool = False

    def __post_init__(self):
        if type(self.other_only) is not bool or type(self.nontoken_only) is not bool:
            raise ValueError("Trigger filter flags must be boolean")
        if self.event == "self_enter" and self.other_only:
            raise ValueError("Self-entry trigger cannot exclude itself")
        if self.event not in ("cast", "enter", "self_enter"):
            raise ValueError("Unsupported trigger event")
        if self.effect not in ("draw", "gain_life", "create_token", "populate"):
            raise ValueError("Unsupported trigger effect")
        if type(self.amount) is not int or not 1 <= self.amount <= 10:
            raise ValueError("Invalid trigger amount")
        if (self.effect == "create_token") != (self.token is not None):
            raise ValueError("Token template required only for create_token")
        if self.effect == "populate" and self.amount != 1:
            raise ValueError("Populate primitive creates one copy before replacements")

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

    def __post_init__(self):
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
