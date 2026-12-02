# Commander Simulator

A modular Python framework for deterministic Commander deck analysis.

## Status — M1 in progress

The current executable analyzes opening hands only. It imports a deck, separates the commander and candidate swaps, checks counts, and runs seeded multiplayer London mulligan experiments using an explicit land-name catalog.

- [Shared product and game design specification](docs/GDD.md)
- [Setup, commands and current limitations](docs/DEVELOPMENT.md)

Python 3.12 or newer. Run from the repository root:

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
commander-sim examples/anikthea-historical.txt --lands examples/anikthea-lands.txt --games 10000 --seed 42
```

The M1 branch adds card metadata and fixed colored-mana payment planning, both independently tested. Next: game state, deterministic turn engine, trace/analytics, sideboard comparison at turn 8, and opponent pressure. No claim of actual win rates or comprehensive card rules coverage.
