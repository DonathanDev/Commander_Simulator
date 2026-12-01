"""Seeded London mulligan experiments; land-count policy only."""
from dataclasses import dataclass, asdict
import random
from statistics import mean
from .deck import Deck

@dataclass(frozen=True)
class LandPolicy:
    minimum: int = 2
    maximum: int = 4
    floor: int = 5
    free_mulligans: int = 1

    def __post_init__(self):
        if not (0 <= self.minimum <= self.maximum <= 7 and
                1 <= self.floor <= 7 and 0 <= self.free_mulligans <= 1):
            raise ValueError("Invalid land policy")

@dataclass(frozen=True)
class Opening:
    trial_seed: int
    attempts: tuple[tuple[str, ...], ...]
    hand: tuple[str, ...]
    bottomed: tuple[str, ...]
    library: tuple[str, ...]
    land_count: int
    first_draw: str

def opening(deck: Deck, land_names: frozenset[str], seed: int,
            policy: LandPolicy = LandPolicy()) -> Opening:
    deck.validate()
    rng = random.Random(seed)
    attempts = []
    while True:
        order = list(range(len(deck.main)))
        rng.shuffle(order)
        shuffled = [deck.main[i] for i in order]
        seven, library = shuffled[:7], shuffled[7:]
        attempts.append(tuple(seven))
        paid = max(0, len(attempts) - 1 - policy.free_mulligans)
        lands = sum(card in land_names for card in seven)
        if policy.minimum <= lands <= policy.maximum or 7 - paid <= policy.floor:
            break
    # Keep near three lands; bottom from excess category, deterministic tie order.
    hand = seven[:]
    bottomed = []
    for _ in range(paid):
        current_lands = sum(card in land_names for card in hand)
        desired = min(3, max(1, len(hand) - 2))
        prefer_land = current_lands > desired
        index = next((i for i in range(len(hand)-1, -1, -1)
                      if (hand[i] in land_names) == prefer_land), len(hand)-1)
        bottomed.append(hand.pop(index))
    library.extend(bottomed)
    return Opening(seed, tuple(attempts), tuple(hand), tuple(bottomed),
                   tuple(library), sum(c in land_names for c in hand), library[0])

def batch(deck: Deck, land_names: frozenset[str], games: int, seed: int,
          policy: LandPolicy = LandPolicy()) -> dict:
    if not 1 <= games <= 100_000:
        raise ValueError("Games must be between 1 and 100,000")
    master = random.Random(seed)
    initial_keeps = seven_keeps = 0
    lands, sizes, samples = [], [], []
    for i in range(games):
        trial = opening(deck, land_names, master.getrandbits(64), policy)
        initial_keeps += len(trial.attempts) == 1
        seven_keeps += len(trial.hand) == 7
        lands.append(trial.land_count)
        sizes.append(len(trial.hand))
        if i < min(3, games):
            samples.append(asdict(trial))
    return {"schema_version": 1, "engine_version": "0.1.0",
            "scope": "opening hands only; no color, card effects, turns or opponents",
            "rng": "Python random.Random / shuffle; master-derived 64-bit trial seeds",
            "deck_digest": deck.digest(), "seed": seed, "games": games,
            "policy": asdict(policy), "deck_land_count": sum(c in land_names for c in deck.main),
            "initial_keep_rate": initial_keeps / games,
            "final_seven_rate": seven_keeps / games,
            "mean_kept_lands": mean(lands), "mean_kept_hand_size": mean(sizes),
            "samples": samples}
