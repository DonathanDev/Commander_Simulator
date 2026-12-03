"""Immutable card metadata; implemented mechanics are tracked separately."""
from dataclasses import dataclass
from enum import StrEnum
import json
from pathlib import Path
from .mana import ManaCost, SYMBOLS

class Coverage(StrEnum):
    METADATA_ONLY = "metadata_only"
    PARTIAL = "partial"
    SUPPORTED = "supported"

@dataclass(frozen=True)
class CardDefinition:
    card_id: str
    name: str
    mana_cost: str | None
    types: tuple[str, ...]
    color_identity: tuple[str, ...]
    roles: tuple[str, ...]
    source_revision: str
    coverage: Coverage
    colors: tuple[str, ...] = ()
    subtypes: tuple[str, ...] = ()
    supertypes: tuple[str, ...] = ()
    power: str | None = None
    toughness: str | None = None
    layout: str = "normal"

    def __post_init__(self):
        if not self.card_id.strip() or not self.name.strip() or not self.source_revision.strip():
            raise ValueError("Card ID, name and source revision required")
        if not self.types or any(not t.strip() for t in self.types):
            raise ValueError("At least one card type required")
        if any(c not in SYMBOLS[:5] or len(c) != 1 for c in self.color_identity):
            raise ValueError("Color identity must contain WUBRG symbols")
        if len(set(self.color_identity)) != len(self.color_identity):
            raise ValueError("Repeated color identity symbol")
        if any(c not in SYMBOLS[:5] or len(c) != 1 for c in self.colors):
            raise ValueError("Card colors must contain WUBRG symbols")
        if len(set(self.colors)) != len(self.colors):
            raise ValueError("Repeated card color symbol")

    @property
    def is_land(self) -> bool:
        return "Land" in self.types

    @property
    def mana_value(self) -> int:
        """Mana value for supported fixed costs; no mana cost has value zero.

        X, unusual hybrid and other unsupported cost shapes still require
        explicit rules support rather than an inferred value.
        """
        return 0 if self.mana_cost is None else self.fixed_cost().total

    def fixed_cost(self) -> ManaCost:
        if self.mana_cost is None:
            raise ValueError(f"{self.name} has no mana cost")
        return ManaCost.parse(self.mana_cost)

class CardCatalog:
    def __init__(self, definitions: tuple[CardDefinition, ...], *, review_provider=None):
        self._review_provider = review_provider
        self._by_id = {c.card_id: c for c in definitions}
        self._by_name = {c.name.casefold(): c for c in definitions}
        if len(self._by_id) != len(definitions) or len(self._by_name) != len(definitions):
            raise ValueError("Duplicate card ID or logical name")

    def resolve(self, name: str) -> CardDefinition:
        try:
            return self._by_name[name.strip().casefold()]
        except KeyError:
            raise ValueError(f"Unknown card: {name}") from None

    def review_context(self, names: tuple[str, ...], question: str = "") -> dict:
        if self._review_provider is not None:
            return self._review_provider(names, question)
        return {"schema_version": 1, "status": "review_required",
                "question": question, "coverage": self.audit(names),
                "cards": [], "limitations": ["No ruling evidence cache attached."]}

    @classmethod
    def from_file(cls, path: Path) -> "CardCatalog":
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw["schema_version"] != 1:
            raise ValueError("Unsupported card catalog schema version")
        cards = tuple(CardDefinition(
            card_id=c["card_id"], name=c["name"], mana_cost=c["mana_cost"],
            types=tuple(c["types"]), color_identity=tuple(c["color_identity"]),
            roles=tuple(c["roles"]), source_revision=c["source_revision"],
            coverage=Coverage(c["coverage"]), colors=tuple(c.get("colors", [])),
            subtypes=tuple(c.get("subtypes", [])), supertypes=tuple(c.get("supertypes", [])),
            power=c.get("power"), toughness=c.get("toughness"),
            layout=c.get("layout", "normal")) for c in raw["cards"])
        return cls(cards)

    def audit(self, names: tuple[str, ...]) -> dict[str, str]:
        report = {}
        for name in sorted(set(names)):
            card = self._by_name.get(name.casefold())
            report[name] = card.coverage.value if card else "unknown"
        return report
