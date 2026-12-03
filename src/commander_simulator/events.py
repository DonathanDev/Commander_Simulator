"""Immutable events and a limited, explicitly authored solo stack."""
from dataclasses import dataclass
from .behaviors import TriggerSpec

@dataclass(frozen=True)
class RulesEvent:
    kind: str
    subjects: tuple[str, ...]
    cast_entry: bool = False

@dataclass(frozen=True)
class StackItem:
    item_id: int
    kind: str
    source_id: str
    subject_id: str
    event: str | None = None
    effect: TriggerSpec | None = None
    source_version: int = 0
    subject_version: int = 0
    ability_index: int = 0
    target_id: str | None = None
    target_version: int | None = None
    chosen_color: str | None = None
    mode_index: int | None = None
    chapter_number: int | None = None


@dataclass(frozen=True)
class LinkedExile:
    """One duration-exile link between two specific zone objects."""
    source_id: str
    source_version: int
    target_id: str
    target_version: int


@dataclass(frozen=True)
class DelayedExile:
    """A one-shot next-end-step trigger linked to the returned object."""
    source_id: str
    source_version: int
    target_id: str
    target_version: int
    due_turn: int
