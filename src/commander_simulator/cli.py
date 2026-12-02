"""CLI entry point for reproducible opening-hand tests."""
import argparse
import json
from pathlib import Path
from .deck import parse_deck
from .opening import batch

def main() -> None:
    parser = argparse.ArgumentParser(description="M0 Commander opening-hand laboratory")
    parser.add_argument("deck", type=Path)
    parser.add_argument("--lands", type=Path, required=True, help="One land name per line; classification input")
    parser.add_argument("--games", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--swap", nargs=2, metavar=("REMOVE", "ADD"))
    args = parser.parse_args()
    try:
        deck = parse_deck(args.deck.read_text(encoding="utf-8"))
        if args.swap:
            deck = deck.swap(*args.swap)
        names = frozenset(line.strip() for line in args.lands.read_text(encoding="utf-8").splitlines() if line.strip())
        if not names.intersection(deck.main):
            raise ValueError("Land catalog matches no main-deck cards")
        print(json.dumps(batch(deck, names, args.games, args.seed), indent=2))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))

if __name__ == "__main__":
    main()
