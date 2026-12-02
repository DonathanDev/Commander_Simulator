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

## M1 checkpoint A — card metadata and payment planning

The public engine interfaces are now:
- CardDefinition, CardCatalog and Coverage in cards.py: immutable metadata, versioned JSON import, names and explicit coverage audit. The synthetic catalog in examples/synthetic-cards.json is a test fixture, not a complete real-card database.
- ManaCost, ManaSource and plan_payment in mana.py: fixed nonnegative generic costs, WUBRG and explicit colorless pips, generic reductions/additions, unconditional tap-source options, tapped/summoning-sick filtering, multi-mana output and floating mana. The pure solver chooses a legal payment plan, without applying changes.
- State search uses capped mana-vector dynamic programming and deterministic tie breaks. It prefers fewer activations and retains flexible sources when possible. It is not yet a strategic planning engine or optimized for very large mana costs/boards.
- Missing or unsupported costs (X, hybrid, phyrexian, snow, alternative costs) raise explicit errors rather than silently reducing to a number. Conditional/restricted sources, sacrifices, multiple activations and ability-dependent outputs remain for later integration.

Run all tests with PYTHONPATH=src python -m unittest discover -s tests -v (POSIX) or after editable installation with python -m unittest discover -s tests -v (all platforms).
Next: game state, phase progression, legal land plays and spell transactions; then supported ability handlers and pilot. Full turn-8 simulations are not yet available.
