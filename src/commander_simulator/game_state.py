"""Per-trial zone and permanent state, separate from immutable definitions."""
from dataclasses import dataclass, field
from enum import StrEnum
from collections import Counter
from .cards import CardDefinition
from .behaviors import TokenSpec
from .mana import Vector, ZERO

class Zone(StrEnum):
    LIBRARY = "library"
    HAND = "hand"
    BATTLEFIELD = "battlefield"
    GRAVEYARD = "graveyard"
    COMMAND = "command"
    EXILE = "exile"
    RESOLVING = "resolving"

class Phase(StrEnum):
    SETUP = "setup"
    UNTAP = "untap"
    UPKEEP = "upkeep"
    DRAW = "draw"
    MAIN1 = "main1"
    COMBAT = "combat"
    MAIN2 = "main2"
    END = "end"
    CLEANUP = "cleanup"

@dataclass(frozen=True)
class CardInstance:
    instance_id: str
    definition: CardDefinition
    is_token: bool = False
    token_spec: TokenSpec | None = None

@dataclass
class PermanentState:
    entered_turn: int
    tapped: bool = False

@dataclass
class GameState:
    cards: dict[str, CardInstance]
    zones: dict[Zone, list[str]]
    commander_id: str
    permanents: dict[str, PermanentState] = field(default_factory=dict)
    turn: int = 0
    phase: Phase = Phase.SETUP
    life: int = 40
    mana_pool: Vector = ZERO
    lands_played: int = 0
    commander_casts: int = 0
    extra_draws: int = 0
    spells_cast: int = 0
    mana_spent: int = 0
    outcome: str | None = None

    def definition(self, instance_id: str) -> CardDefinition:
        return self.cards[instance_id].definition

    def add_tokens(self, instances: tuple[CardInstance, ...], *, tapped: bool = False) -> None:
        """Place a complete batch before any entrance triggers are discovered."""
        ids = [c.instance_id for c in instances]
        if len(set(ids)) != len(ids) or any(i in self.cards for i in ids) or any(not c.is_token for c in instances):
            raise ValueError("Invalid token batch")
        for c in instances:
            self.cards[c.instance_id] = c
            self.zones[Zone.BATTLEFIELD].append(c.instance_id)
            self.permanents[c.instance_id] = PermanentState(self.turn, tapped)
        self.assert_invariants()

    def move(self, instance_id: str, source: Zone, destination: Zone,
             *, tapped: bool = False) -> None:
        if source == destination or instance_id not in self.zones[source]:
            raise ValueError("Invalid zone transition")
        if self.cards[instance_id].is_token:
            raise ValueError("Token zone changes are not implemented")
        self.zones[source].remove(instance_id)
        if source == Zone.BATTLEFIELD:
            del self.permanents[instance_id]
        self.zones[destination].append(instance_id)
        if destination == Zone.BATTLEFIELD:
            self.permanents[instance_id] = PermanentState(self.turn, tapped)
        self.assert_invariants()

    def assert_invariants(self) -> None:
        located = Counter(i for zone in self.zones.values() for i in zone)
        if located != Counter(self.cards.keys()):
            raise AssertionError("Card conservation or duplicate zone membership violated")
        if any(c.is_token and i not in self.permanents for i, c in self.cards.items()):
            raise AssertionError("Token outside supported battlefield zone")
        if set(self.permanents) != set(self.zones[Zone.BATTLEFIELD]):
            raise AssertionError("Permanent state does not match battlefield")
        if self.commander_id not in self.cards:
            raise AssertionError("Commander instance missing")
        if any(n < 0 for n in self.mana_pool) or self.lands_played not in (0, 1):
            raise AssertionError("Invalid mana or land allowance")
