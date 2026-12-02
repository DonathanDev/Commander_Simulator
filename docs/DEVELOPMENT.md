# Development checkpoint — M0
Python 3.12+; no runtime third-party dependencies.

From the repository root:
- Install in a virtual environment with python -m pip install -e .
- Run tests with python -m unittest discover -s tests -v
- Run example: commander-sim examples/anikthea-historical.txt --lands examples/anikthea-lands.txt --games 10000 --seed 42
- For a paired opening-only variant append --swap "Courser of Kruphix" "Overgrowth".

The benchmark is the previously supplied list, not a claim about the latest real deck.
M0 parses plain named sections and common printing suffixes, checks counts and commander separation, applies a land-count-only London mulligan policy and samples opening hands. The manually supplied land catalog is not a validated card database. Singleton/color identity/banlist checks, mana colors, card behaviors, actual turn execution, pressure, skill-aware mulligans and card-impact metrics are not implemented. Thus a nonland-for-nonland swap is intentionally indistinguishable for the land-only policy.
Next: card definitions and explicit behavior coverage, then legal colored-mana solver, turn engine and event traces. Use docs/GDD.md as acceptance contract.
