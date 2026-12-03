"""Per-trial zone and permanent state, separate from immutable definitions."""
from dataclasses import dataclass, field
from enum import StrEnum
from collections import Counter
from .cards import CardDefinition
from .behaviors import TokenSpec
from .characteristics import TemporaryAnimation, KEYWORDS
from .mana import Vector, ZERO, SYMBOLS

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
    plus_counters: int = 0
    minus_counters: int = 0
    damage: int = 0
    attached_to: str | None = None
    attached_to_version: int | None = None
    chosen_color: str | None = None
    named_counters: dict[str, int] = field(default_factory=dict)
    entered_timestamp: int = 0
    temporary_animation: TemporaryAnimation | None = None
    temporary_keywords: tuple[str, ...] = ()
    whip_reanimated: bool = False


def _valid_attachment_fields(target: str | None, version: int | None,
                             chosen_color: str | None) -> bool:
    # Structural validation only: a once-valid attachment may lose its
    # target before state-based actions have been checked.
    if (target is None) != (version is None):
        return False
    if target is not None and (not isinstance(target, str) or not target.strip()
                               or type(version) is not int or version < 0):
        return False
    return (chosen_color is None or
            (isinstance(chosen_color, str) and len(chosen_color) == 1
             and chosen_color in SYMBOLS[:5]))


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
    zone_versions: dict[str, int] = field(default_factory=dict)
    ceased_tokens: set[str] = field(default_factory=set)
    combat_damage: int = 0
    commander_damage: int = 0
    attacks_declared: int = 0
    turn_combat_damage: int = 0
    timestamp: int = 0

    def next_timestamp(self) -> int:
        self.timestamp += 1
        return self.timestamp

    def __post_init__(self) -> None:
        # A card's stable instance ID is for replay; the version marks its
        # current rules object and changes on each actual zone transition.
        for instance_id in self.cards:
            self.zone_versions.setdefault(instance_id, 0)

    def definition(self, instance_id: str) -> CardDefinition:
        return self.cards[instance_id].definition

    def add_tokens(self, instances: tuple[CardInstance, ...], *, tapped: bool | tuple[bool, ...] = False,
                   attachments: tuple[tuple[str, int, str | None] | None, ...] | None = None) -> None:
        """Place a complete batch before any entrance triggers are discovered."""
        ids = [c.instance_id for c in instances]
        if len(set(ids)) != len(ids) or any(i in self.cards for i in ids) or any(not c.is_token for c in instances):
            raise ValueError("Invalid token batch")
        if attachments is not None and (len(attachments) != len(instances) or any(
                a is not None and (not _valid_attachment_fields(*a) or a[0] not in self.permanents
                or self.zone_versions[a[0]] != a[1]) for a in attachments)):
            raise ValueError("Invalid token attachments")
        if type(tapped) is not bool and (not isinstance(tapped, tuple) or len(tapped) != len(instances)
                or any(type(t) is not bool for t in tapped)):
            raise ValueError("Invalid token tapped entries")
        timestamp = self.next_timestamp() if instances else self.timestamp
        for index, c in enumerate(instances):
            self.cards[c.instance_id] = c
            self.zone_versions[c.instance_id] = 0
            self.zones[Zone.BATTLEFIELD].append(c.instance_id)
            target, version, color = (attachments[index] if attachments is not None else None) or (None, None, None)
            self.permanents[c.instance_id] = PermanentState(
                self.turn, tapped if type(tapped) is bool else tapped[index], attached_to=target, attached_to_version=version, chosen_color=color,
                entered_timestamp=timestamp)
        self.assert_invariants()

    def move(self, instance_id: str, source: Zone, destination: Zone,
             *, tapped: bool = False, attached_to: str | None = None,
             attached_to_version: int | None = None,
             chosen_color: str | None = None, whip_reanimated: bool = False) -> None:
        if (source not in self.zones or destination not in self.zones
                or source == destination or instance_id not in self.zones[source]):
            raise ValueError("Invalid zone transition")
        if type(whip_reanimated) is not bool or (whip_reanimated and destination != Zone.BATTLEFIELD):
            raise ValueError("Invalid Whip entry flag")
        if not _valid_attachment_fields(attached_to, attached_to_version, chosen_color):
            raise ValueError("Invalid attachment metadata")
        if destination != Zone.BATTLEFIELD and any(
                value is not None for value in (attached_to, attached_to_version, chosen_color)):
            raise ValueError("Attachment metadata requires a battlefield destination")
        if self.cards[instance_id].is_token:
            if source != Zone.BATTLEFIELD:
                raise ValueError("Token cannot change zones again after leaving the battlefield")
            if destination not in (Zone.GRAVEYARD, Zone.EXILE, Zone.HAND, Zone.LIBRARY):
                raise ValueError("Unsupported token zone destination")
        self.zones[source].remove(instance_id)
        if source == Zone.BATTLEFIELD:
            del self.permanents[instance_id]
        self.zones[destination].append(instance_id)
        if destination == Zone.BATTLEFIELD:
            self.permanents[instance_id] = PermanentState(
                self.turn, tapped, attached_to=attached_to,
                attached_to_version=attached_to_version, chosen_color=chosen_color,
                entered_timestamp=self.next_timestamp(), whip_reanimated=whip_reanimated)
        self.zone_versions[instance_id] += 1
        self.assert_invariants()

    def cease_tokens(self) -> tuple[str, ...]:
        """Remove off-battlefield tokens at the state-based action boundary.

        This is not another zone change. Keep immutable card records and the
        final zone version available for replay and pending ability metadata.
        """
        ceased = []
        for zone, instances in self.zones.items():
            if zone == Zone.BATTLEFIELD:
                continue
            keep = []
            for instance_id in instances:
                if self.cards[instance_id].is_token:
                    ceased.append(instance_id)
                else:
                    keep.append(instance_id)
            instances[:] = keep
        self.ceased_tokens.update(ceased)
        self.assert_invariants()
        return tuple(ceased)

    def assert_invariants(self) -> None:
        located = Counter(i for zone in self.zones.values() for i in zone)
        if any(i not in self.cards or not self.cards[i].is_token for i in self.ceased_tokens):
            raise AssertionError("Only known token records may cease to exist")
        if located != Counter(self.cards.keys() - self.ceased_tokens):
            raise AssertionError("Card conservation or duplicate zone membership violated")
        if self.zone_versions.keys() != self.cards.keys() or any(
                type(v) is not int or v < 0 for v in self.zone_versions.values()):
            raise AssertionError("Invalid zone version records")
        if any(self.cards[i].is_token for zone in (Zone.COMMAND, Zone.RESOLVING)
               for i in self.zones[zone]):
            raise AssertionError("Token outside supported zones")
        if set(self.permanents) != set(self.zones[Zone.BATTLEFIELD]):
            raise AssertionError("Permanent state does not match battlefield")
        if any(type(n) is not int or n < 0 for p in self.permanents.values()
               for n in (p.plus_counters, p.minus_counters, p.damage)):
            raise AssertionError("Invalid counters or damage")
        if any(not isinstance(p.named_counters, dict) or any(
                not isinstance(k, str) or not k.strip() or type(v) is not int or v < 0
                for k, v in p.named_counters.items()) for p in self.permanents.values()):
            raise AssertionError("Invalid named counters")
        if any(type(p.entered_timestamp) is not int or not 0 <= p.entered_timestamp <= self.timestamp
               or (p.temporary_animation is not None and (
                   not isinstance(p.temporary_animation, TemporaryAnimation)
                   or not p.entered_timestamp <= p.temporary_animation.timestamp <= self.timestamp))
               or type(p.whip_reanimated) is not bool
               or not isinstance(p.temporary_keywords, tuple) or not set(p.temporary_keywords) <= set(KEYWORDS)
               for p in self.permanents.values()):
            raise AssertionError("Invalid continuous-effect metadata")
        if any(not _valid_attachment_fields(p.attached_to, p.attached_to_version, p.chosen_color)
               for p in self.permanents.values()):
            raise AssertionError("Invalid attachment metadata")
        if self.commander_id not in self.cards:
            raise AssertionError("Commander instance missing")
        if any(n < 0 for n in self.mana_pool) or (type(self.lands_played) is not int or self.lands_played < 0):
            raise AssertionError("Invalid mana or land allowance")
