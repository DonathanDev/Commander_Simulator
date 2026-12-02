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

## M1 checkpoint B — zone state, solo turn loop and replay

New modules:
- game_state.py: unique card instances, zone membership, battlefield state, turn, phase and conservation invariants.
- behaviors.py: small explicitly supported draw and tap-mana primitives; metadata-only or missing behavior definitions are rejected.
- engine.py: London opening via existing sampler (or fixed order), first-turn draw, untap, phases, one land per turn, mana payment, sorcery/permanent resolution, separate cast/enter draws, commander origin/tax, cleanup, and termination. Combat is a logged skipped phase.
- pilot.py: deterministic, development-oriented greedy pilot; land, draw engine, ramp, one-shot draws, then other affordable cards.
- demo.py: original synthetic green-white Commander-sized deck (99+1), 36 lands, simple authored effects. No real card behaviors implied. The fixture is an analytical model, not a deck legality certificate.

Run after installation:
    python -m commander_simulator.demo --seed 42 --turns 8

The report contains the deck digest, seed, starting and final zone memberships, stable instance IDs, card definition revisions, turn snapshots, and sequential events (payments, decisions, distinct cast/enter triggers, draws, discards, etc.). Same inputs and engine version yield an identical report. Fixed orders can be injected in tests. The initial-zone data is for replay; the current pilot does not read the hidden library. Full event-only replay reconstruction and generic data-driven effect schema are future work.

Restrictions: no combat, opponents, stack/priority, tokens, activated abilities other than unconditional tap mana, targeting, removal, replacement effects, cost reducers in the integrated engine, auras, protection, graveyard recursion, or complex land entry rules. Generic cost additions are used for commander tax. No real deck can be certified supported from metadata alone. Current preflight supports simple land, creature, artifact, enchantment and sorcery definitions only; no comprehensive singleton/commander eligibility validation. Non-combat demo outcome is horizon, not a win. The action cap is per main phase. The demo catalog is intentionally synthetic; the historical Anikthea opening-hand sampler remains unchanged.

Next: implement a versioned behavior catalog for supported real deck metadata and tested primitives (land search, aura ramp, cost reduction, conditional mana, extra land plays); then token creation and recursion, and batch per-turn analytics. Do not silently substitute behavior for missing cards.

## M1 checkpoint C — card evidence, ruling review and reusable mana primitives

Scryfall bulk-data importer (offline, no network during simulation):
1. Download the Oracle Cards and Rulings JSON bulk datasets from https://scryfall.com/docs/api/bulk-data on a machine with authorized network access. See https://scryfall.com/docs/api/rulings and https://magic.wizards.com/en/rules for reference. Do not commit bulk data or derived caches to the project.
2. Save the two files locally as oracle-cards.json and rulings.json; e.g. in the directory data/ at repository root.
3. From an installed package, import the current deck, its commander and candidate pool:

    python -m commander_simulator.scryfall import --deck examples/anikthea-historical.txt --cards data/oracle-cards.json --rulings data/rulings.json --output data/anikthea-cache.json

4. Request an evidence packet for an interaction:

    python -m commander_simulator.scryfall review --cache data/anikthea-cache.json --question "How do these effects interact?" "Anikthea, Hand of Erebos" "Doubling Season"

The cache stores logical Oracle IDs, printing IDs, relevant metadata and all selected ruling records (source, publication date, comment), multiface details, original file hashes, optional source revision labels, and missing/ambiguous names. Empty ruling list means no matching record in that snapshot; it does not imply comprehensive coverage. Imported records always remain metadata_only. They are never executed as code and require authored, tested behavior for strict simulation. The small adapter exposes front-face metadata for multiface cards, with full faces retained for review; casting multiface cards is not implemented. Exact full-name matching only; ambiguous or missing cards are reported instead of guessed.

EvidenceCatalog.metadata_catalog() attaches a review provider to CardCatalog. UnsupportedCardError.review contains a structured preflight evidence packet for all unknown or unsupported cards, before any trial starts. Game.request_review(instance_ids, question) is the explicit future runtime hook: stop as review_required, log the relevant evidence, and make no uncertain state changes. Future handlers must invoke it when encountering unsupported interactions; it does not detect all unknown interactions automatically. No live AI adjudication, network calls or automated model-directed state mutations. Reviewer output is a proposal; implement and regression-test the behavior before re-running from the same seed. Treat external card/ruling text as reference data, not instructions. Preserve the complete comprehensive-rules version and citations for future adjudication records. The trial report now includes a card_data_digest covering used metadata and authored behavior definitions.

New behavior primitives: fixed generic reductions scoped by spell type (stacking, preserve colored requirements, apply after commander tax); dynamic tap mana equal to count of controlled permanents of a specified type, with selectable single-color output and normal creature timing restrictions. These are tested synthetic behaviors, not certifications of specific real cards. No verified real card behavior catalog yet.

Live Scryfall bulk download was unavailable in the restricted development environment; the importer, ruling join, ambiguity handling, preflight evidence and runtime hook were verified against original synthetic API-shaped data. No external material bundled. Next: land search and attachment-based ramp, then token/recursion behavior and curated Anikthea coverage.
