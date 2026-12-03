"""Pure, deterministic payment planning for fixed generic and WUBRGC costs.

A source may be activated at most once per plan. Unconditional and {1}-cost
tap-based mana abilities are represented here; other activation costs,
restrictions, phyrexian, monocolored hybrid (twobrid), snow and X require
future rules support. Ordinary two-color hybrid symbols are supported.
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
    hybrid: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        if type(self.generic) is not int or self.generic < 0:
            raise ValueError("Generic cost must be a nonnegative integer")
        _validate(self.required)
        if not isinstance(self.hybrid, tuple) or any(
                not isinstance(pair, tuple) or len(pair) != 2
                or any(not isinstance(c, str) or len(c) != 1 or c not in SYMBOLS[:5] for c in pair)
                or pair[0] == pair[1] for pair in self.hybrid):
            raise ValueError("Hybrid symbols require pairs of distinct WUBRG colors")

    @classmethod
    def parse(cls, raw: str) -> "ManaCost":
        if not isinstance(raw, str) or not re.fullmatch(r"(?:\{(?:[0-9]+|[WUBRGC]|[WUBRG]/[WUBRG])\})+", raw):
            raise ValueError(f"Unsupported or malformed mana cost: {raw!r}")
        symbols = re.findall(r"\{([^}]+)\}", raw)
        return cls(sum(int(s) for s in symbols if s.isdigit()),
                   mana(*(s for s in symbols if not s.isdigit() and "/" not in s)),
                   tuple(tuple(s.split("/")) for s in symbols if "/" in s))

    @property
    def total(self) -> int:
        return self.generic + sum(self.required) + len(self.hybrid)

    @property
    def color_needs(self) -> Vector:
        """Potential demand by color, not simultaneously mandatory pips.

        Each hybrid symbol contributes to both alternative colors here.
        Useful for source caps and heuristic mana-base planning, but use
        requirement_options() or plan_payment() to establish castability.
        """
        if not self.hybrid:
            return self.required
        return tuple(fixed + sum(c in pair for pair in self.hybrid)
                     for c, fixed in zip(SYMBOLS, self.required))

    def requirement_options(self) -> tuple[Vector, ...]:
        """All distinct fixed colored requirements, in deterministic order."""
        if not self.hybrid:
            return (self.required,)
        options = {self.required}
        for pair in self.hybrid:
            pip_options = tuple(mana(c) for c in pair)
            options = {_add(vector, pip) for vector in options for pip in pip_options}
        return tuple(sorted(options))

    def reduce_generic(self, amount: int) -> "ManaCost":
        if type(amount) is not int or amount < 0:
            raise ValueError("Reduction must be a nonnegative integer")
        return ManaCost(max(0, self.generic - amount), self.required, self.hybrid)

    def add_generic(self, amount: int) -> "ManaCost":
        if type(amount) is not int or amount < 0:
            raise ValueError("Additional cost must be a nonnegative integer")
        return ManaCost(self.generic + amount, self.required, self.hybrid)

@dataclass(frozen=True)
class ManaSource:
    source_id: str
    options: tuple[Vector, ...]
    tapped: bool = False
    creature: bool = False
    summoning_sick: bool = False
    haste: bool = False
    paid_options: tuple[Vector, ...] = ()

    def __post_init__(self):
        if not self.source_id or not (self.options or self.paid_options):
            raise ValueError("Mana source needs an ID and output options")
        for option in (*self.options, *self.paid_options):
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
    input_mana: Vector = ZERO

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
    if any(s.paid_options for s in available):
        return _plan_paid(cost, available, pool)
    caps = tuple(n + cost.generic for n in cost.color_needs)
    requirements = cost.requirement_options()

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

    if not cost.hybrid:
        # Preserve the simple hot path for conventional fixed costs.
        feasible = [(r, cost.required) for r in states.values()
                    if all(n >= required for n, required in zip(r[1], cost.required))
                    and sum(r[1]) >= cost.total]
    else:
        feasible = []
        for record in states.values():
            if sum(record[1]) < cost.total:
                continue
            # Choose one complete assignment, rather than greedily spending
            # hybrid symbols, so overlapping alternatives cannot strand a pip.
            required = next((option for option in requirements
                             if all(n >= r for n, r in zip(record[1], option))), None)
            if required is not None:
                feasible.append((record, required))
    if not feasible:
        return None
    (activations, generated, _), required = min(feasible, key=lambda pair: score(pair[0]))
    spent = list(required)
    remaining_generic = cost.generic
    # Spend colorless first, then abundant colors. Preserve unused mana.
    order = sorted(range(6), key=lambda i: (i != 5, -(generated[i] - spent[i]), i))
    for i in order:
        amount = min(remaining_generic, generated[i] - spent[i])
        spent[i] += amount
        remaining_generic -= amount
    remaining = tuple(n - use for n, use in zip(generated, spent))
    return Payment(activations, tuple(spent), remaining)


def _plan_paid(cost: ManaCost, sources: list[ManaSource], pool: Vector) -> Payment | None:
    """Exact sequential search for the bounded {1}, tap mana ability subset.

    Free sources can be activated before any paid source without reducing
    feasibility. Enumerate their output states, then search unused paid
    sources in legal activation order, spending an existing mana first.
    No source may pay for its own activation or be activated twice.
    """
    paid = [s for s in sources if s.paid_options]
    free = [s for s in sources if not s.paid_options]
    requirements = cost.requirement_options()

    def score(acts, values, flexibility):
        return (len(acts), flexibility, sum(values),
                tuple((a.source_id, a.output, a.input_mana) for a in acts))

    def flex(source):
        return len(set(source.options)) + len(set(source.paid_options))

    # A color can be needed for its fixed/hybrid pips, all generic pips,
    # and at most one input per remaining paid source. Surplus beyond
    # that bound cannot change feasibility; retain the actual amounts
    # in the winning record for payment and replay.
    needs = cost.color_needs

    def capped(values, remaining_paid):
        return tuple(min(v, need + cost.generic + remaining_paid)
                     for v, need in zip(values, needs))

    def payable(values):
        return sum(values) >= cost.total and any(
            all(v >= n for v, n in zip(values, required))
            for required in requirements)

    # Each useful free activation supplies at least one unit ultimately
    # consumed by the spell or a paid activation. A shorter already
    # feasible free-only plan also bounds the number of activations.
    max_free = cost.total + len(paid)
    states = {capped(pool, len(paid)): (pool, (), 0)}
    if payable(pool):
        max_free = 0
    for source in free:
        updated = dict(states)
        for values, acts, flexibility in states.values():
            if len(acts) >= max_free or payable(values):
                continue
            for option in sorted(set(source.options)):
                new = _add(values, option)
                new_acts = acts + (Activation(source.source_id, option),)
                new_flex = flexibility + flex(source)
                state = capped(new, len(paid))
                old = updated.get(state)
                if old is None or score(new_acts, new, new_flex) < score(old[1], old[0], old[2]):
                    updated[state] = (new, new_acts, new_flex)
                if payable(new):
                    max_free = min(max_free, len(new_acts))
        states = {key: record for key, record in updated.items()
                  if len(record[1]) <= max_free}

    best = None
    best_score = None
    seen = {}

    def visit(values, acts, flexibility, mask):
        nonlocal best, best_score
        rank = score(acts, values, flexibility)
        key = (capped(values, len(paid) - mask.bit_count()), mask)
        if key in seen and seen[key] <= rank:
            return
        seen[key] = rank
        if best_score is not None and len(acts) > best_score[0]:
            return
        if sum(values) >= cost.total:
            required = next((r for r in requirements
                             if all(v >= n for v, n in zip(values, r))), None)
            if required is not None:
                if best_score is None or rank < best_score:
                    spent = list(required)
                    generic = cost.generic
                    for i in sorted(range(6), key=lambda i: (i != 5, -(values[i] - spent[i]), i)):
                        n = min(generic, values[i] - spent[i])
                        spent[i] += n
                        generic -= n
                    best = Payment(acts, tuple(spent), tuple(v-n for v,n in zip(values,spent)))
                    best_score = rank
                return
        if best_score is not None and len(acts) >= best_score[0]:
            return
        for i, source in enumerate(paid):
            bit = 1 << i
            if mask & bit:
                continue
            for option in sorted(set(source.options)):
                visit(_add(values, option), acts + (Activation(source.source_id, option),),
                      flexibility + flex(source), mask | bit)
            for color, amount in enumerate(values):
                if amount == 0:
                    continue
                payment = mana(SYMBOLS[color])
                after_cost = tuple(v-n for v,n in zip(values,payment))
                for option in sorted(set(source.paid_options)):
                    visit(_add(after_cost, option),
                          acts + (Activation(source.source_id, option, payment),),
                          flexibility + flex(source), mask | bit)

    for values, acts, flexibility in sorted(
            states.values(), key=lambda record: score(record[1], record[0], record[2])):
        visit(values, acts, flexibility, 0)
    return best
