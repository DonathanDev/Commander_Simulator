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

## M1 checkpoint D — ordered triggers, stack and token creation

The solo turn engine now maintains a stack of immutable StackItem records (events.py). Casting moves the card to RESOLVING, puts a spell item on the stack, discovers cast triggers, and orders the resulting trigger items above it. Resolving a permanent spell generates a separate entrance event. Land plays generate an entrance, not a cast. Trigger discovery is against the battlefield after the whole entrance batch, so new entrants can observe themselves and their simultaneous peers. Each matching authored ability produces one trigger per subject. Triggers created during resolution are placed above the remaining stack. No new player action or phase advancement while stack items are pending. The engine auto-passes priority; no multiplayer APNAP, counterspells, instants or priority windows yet.

Behavior.triggers accepts immutable TriggerSpec(event, effect, subject_type, amount, token, other_only, nontoken_only) records for cast, enter, self_enter and draw, gain_life, create_token, populate. Type/other/nontoken predicates are explicit. Each trigger is one single-effect instruction (compound abilities and intervening-if clauses not implemented). Legacy draw primitives translate to the same stack; draw_on_self_enter=N represents one trigger drawing N cards. The development pilot chooses a stable bottom-to-top trigger order, putting creation above populate, and chooses which creature token to populate at resolution, favoring multiplier engines. A custom pilot can supply order_triggers(game, pending) returning every item ID exactly once and choose_populate(game, candidates) returning a legal ID. Default without hooks stays deterministic. This is not an optimized search policy.

TokenSpec defines plain immutable token characteristics (name, supported permanent types, colors, subtypes, fixed base P/T for creatures); generated plain tokens have no implemented abilities. Game.create_tokens and Game.create_copies are effect-handler primitives only, not legal player actions; direct controlled test calls require resolve_stack afterward. Copies of explicitly opted-in authored nonland/nonlegendary permanents (Behavior.copyable=True) reuse their authored definition and behavior. Copies of such tokens or plain tokens keep their supported characteristics, not tapped state, entry turn or commander status. Unverified copy sources request review before creating tokens. This does NOT yet implement complete copiable values, legendary metadata, copy-modifying effects, Anikthea's graveyard/exile and 3/3 Zombie modification, continuous effects, counters, token deaths, or token cessation. Token zone changes are rejected rather than resolved incorrectly.

Behavior.token_multiplier represents an unconditional controlled-token-creation replacement, not a triggered ability. All applicable existing sources are snapshotted before each creation event and applied once. These pure multipliers commute; general replacement choice/order and conditions are future work. The entire adjusted batch enters simultaneously, with unique token IDs and new entry turn. No cast triggers from token creation. Regression: one multiplier -> copy creates two -> populate creates eight -> eleven multipliers -> next creation yields 2048 tokens. This is a synthetic test of the mechanics, not a certification of any real card or full deck. Rules reference: https://magic.wizards.com/en/rules and Wizard's Commander 2019 release notes (populate/copy characteristics), https://magic.wizards.com/en/news/feature/commander-2019-edition-release-notes-2019-08-09 .

Safety limits: token_limit (default 8192 created tokens per trial), stack_limit (default 50000 pending/discovered items or resolutions per drain). If a limit is exceeded, terminate with token_cap or stack_cap: not a completed horizon, victory or inferred infinite loop. A token creation event is never partially materialized because of the token limit. Stack discovery caps can occur after the actual entrance batch; records are diagnostic, not valid completed outcomes. Runtime review events include seed, card-data digest, snapshot, pending stack and battlefield state alongside ruling evidence. Explicit supported handlers only; no automatic rules interpretation.

Replay schema version 2 includes token markers/templates, additional event and stack item IDs, trigger ordering, replacement applications, token counts, pending stack and cap configuration. The original demo retains the same seed-42 turn-8 outcome and 19 extra draws; new tests cover nested ordering, simultaneous entrance, no cast on token creation, multiplication, populate constraints, copy guard, caps and deterministic token replay. Current suite: 64 tests.

Next: multi-effect abilities, graveyard/exile movement and modified token copies, token cessation and state-based actions, then continuous effects, aura ramp, land search and curated real-card integration. The eventual target is turn 6–8 actual deck trials; no win rates are asserted yet.
