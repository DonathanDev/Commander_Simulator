"""Explicit, bounded behavior primitives for synthetic goldfish fixtures."""
from dataclasses import dataclass
from .mana import ManaSource, Vector

@dataclass(frozen=True)
class Behavior:
    mana_options: tuple[Vector, ...] = ()
    enters_tapped: bool = False
    haste: bool = False
    draw_on_cast_type: str | None = None
    draw_on_enter_type: str | None = None
    draw_on_resolve: int = 0
    draw_on_self_enter: int = 0

    def __post_init__(self):
        if self.mana_options:
            ManaSource("validate", self.mana_options)
        if any(type(n) is not int or not 0 <= n <= 10
               for n in (self.draw_on_resolve, self.draw_on_self_enter)):
            raise ValueError("Draw primitives require 0–10 cards")
