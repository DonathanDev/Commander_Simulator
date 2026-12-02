"""Pure, deterministic payment planning for fixed generic and WUBRGC costs.

A source may be activated at most once per plan. Only unconditional
tap-based mana abilities are represented here; other activation costs,
restrictions, hybrid, phyrexian, snow and X require future rules support.
"""
from dataclasses import dataclass
import re

SYMBOLS = "WUBRGC"
Vector = tuple[int, int, int, int, int, int]
ZERO: Vector = (0, 0, 0, 0, 0, 0)

def _validate(values: Vector) -> None:
    if len(values) != 6 or any(type(n) is not int or n < 0 for n in values):
        raise ValueError("Mana must contain six nonnegative integers")

def mana(*symbols: str) -> Vector:
    if any(s not in SYMBOLS or len(s) != 1 for s in symbols):
        raise ValueError("Expected individual WUBRGC mana symbols")
    return tuple(symbols.count(c) for c in SYMBOLS)

def _add(a: Vector, b: Vector) -> Vector:
    return tuple(x + y for x, y in zip(a, b))

@dataclass(frozen=True)
class ManaCost:
    generic: int
    required: Vector = ZERO

    def __post_init__(self):
        if type(self.generic) is not int or self.generic < 0:
            raise ValueError("Generic cost must be a nonnegative integer")
        _validate(self.required)

    @classmethod
    def parse(cls, raw: str) -> "ManaCost":
        if not re.fullmatch(r"(?:\{(?:[0-9]+|[WUBRGC])\})+", raw):
            raise ValueError(f"Unsupported or malformed mana cost: {raw!r}")
        symbols = re.findall(r"\{([^}]+)\}", raw)
        return cls(sum(int(s) for s in symbols if s.isdigit()),
                   mana(*(s for s in symbols if not s.isdigit())))

    @property
    def total(self) -> int:
        return self.generic + sum(self.required)

    def reduce_generic(self, amount: int) -> "ManaCost":
        if type(amount) is not int or amount < 0:
            raise ValueError("Reduction must be a nonnegative integer")
        return ManaCost(max(0, self.generic - amount), self.required)

    def add_generic(self, amount: int) -> "ManaCost":
        if type(amount) is not int or amount < 0:
            raise ValueError("Additional cost must be a nonnegative integer")
        return ManaCost(self.generic + amount, self.required)

@dataclass(frozen=True)
class ManaSource:
    source_id: str
    options: tuple[Vector, ...]
    tapped: bool = False
    creature: bool = False
    summoning_sick: bool = False
    haste: bool = False

    def __post_init__(self):
        if not self.source_id or not self.options:
            raise ValueError("Mana source needs an ID and output options")
        for option in self.options:
            _validate(option)
            if not sum(option):
                raise ValueError("Mana activation must produce mana")

    @property
    def available(self) -> bool:
        return not self.tapped and not (self.creature and self.summoning_sick and not self.haste)

@dataclass(frozen=True)
class Activation:
    source_id: str
    output: Vector

@dataclass(frozen=True)
class Payment:
    activations: tuple[Activation, ...]
    spent: Vector
    remaining: Vector

def plan_payment(cost: ManaCost, sources: tuple[ManaSource, ...],
                 pool: Vector = ZERO) -> Payment | None:
    """Find a legal plan without mutating anything.

    Prefer fewer activations, then fewer flexible sources, then less total
    generated mana. Deterministic tie-breaking is not a full strategic pilot.
    """
    _validate(pool)
    if len({s.source_id for s in sources}) != len(sources):
        raise ValueError("Duplicate mana source ID")
    available = sorted((s for s in sources if s.available), key=lambda s: s.source_id)
    caps = tuple(n + cost.generic for n in cost.required)

    def key(values: Vector) -> Vector:
        return tuple(min(n, cap) for n, cap in zip(values, caps))

    # State key caps irrelevant excess; values retain actual outputs for replay.
    # Record: activations, actual mana, total option count.
    states = {key(pool): ((), pool, 0)}

    def score(record):
        activations, generated, flexibility = record
        return (len(activations), flexibility, sum(generated),
                tuple((a.source_id, a.output) for a in activations))

    for source in available:
        updated = dict(states)
        for activations, generated, flexibility in states.values():
            for option in sorted(set(source.options)):
                new_mana = _add(generated, option)
                state = key(new_mana)
                record = (activations + (Activation(source.source_id, option),),
                          new_mana, flexibility + len(set(source.options)))
                if state not in updated or score(record) < score(updated[state]):
                    updated[state] = record
        states = updated

    feasible = [r for r in states.values()
                if all(n >= required for n, required in zip(r[1], cost.required))
                and sum(r[1]) >= cost.total]
    if not feasible:
        return None
    activations, generated, _ = min(feasible, key=score)
    spent = list(cost.required)
    remaining_generic = cost.generic
    # Spend colorless first, then abundant colors. Preserve unused mana.
    order = sorted(range(6), key=lambda i: (i != 5, -(generated[i] - spent[i]), i))
    for i in order:
        amount = min(remaining_generic, generated[i] - spent[i])
        spent[i] += amount
        remaining_generic -= amount
    remaining = tuple(n - use for n, use in zip(generated, spent))
    return Payment(activations, tuple(spent), remaining)
