"""Explicit, bounded behavior primitives for synthetic goldfish fixtures."""
from dataclasses import dataclass
from .mana import ManaSource, Vector, SYMBOLS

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

    def __post_init__(self):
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
