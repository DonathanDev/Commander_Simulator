"""Immutable events and a limited, explicitly authored solo stack."""
from dataclasses import dataclass
from .behaviors import TriggerSpec

@dataclass(frozen=True)
class RulesEvent:
    kind: str
    subjects: tuple[str, ...]

@dataclass(frozen=True)
class StackItem:
    item_id: int
    kind: str
    source_id: str
    subject_id: str
    event: str | None = None
    effect: TriggerSpec | None = None
