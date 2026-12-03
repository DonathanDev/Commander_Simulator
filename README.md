# Commander Simulator

A modular Python framework for deterministic Commander deck analysis.

## Status — M1 in progress

The original commander-sim executable analyzes opening hands. It imports a deck, separates the commander and candidate swaps, checks counts, and runs seeded multiplayer London mulligan experiments using an explicit land-name catalog.

- [Shared product and game design specification](docs/GDD.md)
- [Setup, commands and current limitations](docs/DEVELOPMENT.md)
- [Current technical handoff and recovery checklist](docs/HANDOFF.md)
- [Standing development workflow](docs/DEVELOPMENT_WORKFLOW.md)
- [Start a fresh development session](docs/NEW_SESSION.md)

**Current stable gameplay:** checkpoint R (89/100 canonical physical cards historically validated). Checkpoint S is open as [draft PR #5](https://github.com/DonathanDev/Commander_Simulator/pull/5) on `m1-paid-mana-foundation`. Both Python CI jobs passed 392 tests, 15 actual-data tests skipped. Original pinned data must be recovered and validated before merging. See the handoff before resuming.

Python 3.12 or newer. Run from the repository root:

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
commander-sim examples/anikthea-historical.txt --lands examples/anikthea-lands.txt --games 10000 --seed 42
```

M1 now adds card metadata, fixed colored-mana payment planning, a bounded solo turn engine and a synthetic eight-turn replay. Run the demo with python -m commander_simulator.demo --seed 42 --turns 8. The turn engine accepts only explicitly supported definitions. At the initial M1 stage, real-card behaviors and combat were not yet available; later checkpoints below add bounded support. Opponent pressure and full-deck sideboard comparisons remain gated. No claim of actual win rates or comprehensive card rules coverage.

Card evidence: the offline Scryfall bulk-data adapter imports card metadata and card-specific rulings for a deck and its candidates. See the M1 checkpoint C in docs/DEVELOPMENT.md for commands, review behavior and limitations. Imported cards remain metadata-only until their behaviors are explicitly implemented and tested.

M1 checkpoint D adds a solo auto-pass stack, ordered cast/entrance triggers, draw/life/token/populate primitives, and unconditional token multipliers applied before simultaneous entrance. A 2,048-token stress regression is included. Replay schema is now version 2 (token IDs, stack and cap diagnostics). These are curated mechanics only: general priority, state-based actions, arbitrary copy effects, combat, and real-card coverage remain incomplete.

M1 checkpoint E adds ordered compound abilities, deferred trigger placement, mill/discard and graveyard targeting, modified black 3/3 Zombie enchantment copies with inherited behavior, optional once-per-turn subject copying, and token cessation. Replay schema v3 includes zone-object versions and ceased-token history. These are tested primitives; actual Anikthea attack triggers, complete state-based actions, combat and unsupported real cards remain gated.


M1 checkpoint F adds effective creature characteristics, additive anthems, +1/+1 and -1/-1 counters, supported state-based actions, and opt-in unblocked combat with attack and death triggers. Run `python -m commander_simulator.demo --seed 42 --turns 8 --combat` to measure damage and lifelink. Replay schema v4 includes per-turn/cumulative combat and commander damage, attacker counts and final permanent state. This is a goldfish metric, not an opponent model or win rate. The default noncombat benchmark is unchanged; the supported real-card catalog is still under development.


M1 checkpoint G adds qualified library-to-battlefield land searches with deterministic shuffling, intrinsic basic-land-type mana, attached-land ramp bonuses, chosen-color land Auras, additional land plays, and effects that add all basic land types. Run `python -m commander_simulator.demo --seed 42 --turns 8 --ramp --combat` for the new synthetic ramp fixture. Replay schema v5 records search/shuffle events, Aura attachment targets and object versions, and land play allowance. The default synthetic fixture remains the same, and full real-card deck support is still pending.


## M0.5 — shared knowledge database

The local SQLite reference layer now imports Scryfall Oracle cards, card rulings and the Wizards Comprehensive Rules from JSON/JSONL and text source files. It supports exact identity, numbered rules, glossary, full-text search and versioned evidence packets. Both Python and Godot may consume it independently. See [build commands, schema and actual-data validation](docs/KNOWLEDGE.md). The reference database and source files are not committed. All imported cards remain metadata-only until explicit supported behaviors are implemented.

## M1 checkpoint H — reviewed real cards

The first handwritten handler pass supports 37 named cards in the four-player solo goldfish scope. Each handler is gated by its reviewed Oracle/rulings fingerprint and the pinned Comprehensive Rules hash. Audit the historical deck with `python -m commander_simulator.curated --database data/processed/mtg_knowledge.db --deck examples/anikthea-canonical.txt`. Add `--run --combat` only for supported decks; strict preflight rejects uncovered cards. See [checkpoint H](docs/DEVELOPMENT.md#m1-checkpoint-h--curated-real-card-catalog-first-pass) for coverage, smoke fixture commands and limitations. The historical list has not reached runnable coverage yet.

## M1 checkpoint I — advanced land mechanics

13 more actual land handlers now support conditional tapped entry, life and reveal choices, basic-land requirements, mandatory bounce, scry 1 and main-phase cycling. Replay schema v6 and development pilot v3 record choices and life payments. See [checkpoint I](docs/DEVELOPMENT.md#m1-checkpoint-i--advanced-land-entry-bounce-scry-and-cycling). 59/100 historical Anikthea cards are now supported within the solo rules scope, including 32/35 land slots; real-deck preflight remains strict.

## M1 checkpoint J — graveyard and recursion

Six additional actual card handlers support upkeep/first-main triggers, library-to-graveyard tutoring, conditional mill recovery, targeted graveyard recursion, activated abilities and enchantment departure triggers. Explicitly supported legendary copies now obey the legend rule without inheriting commander designation. Replay schema v7 and development pilot v4 add the related events and choices. See [checkpoint J](docs/DEVELOPMENT.md#m1-checkpoint-j--graveyard-phase-triggers-and-targeted-recursion). Historical coverage is 65/100 physical cards (33/35 land slots); full-deck preflight still rejects uncovered behavior. Aura copies, mass return and general priority remain gated.

## M1 checkpoint K — Aura copying and mass return

Land-Aura copies now make fresh attachment/color choices; unsupported Aura types remain gated. Eerie Ultimatum returns distinct-name permanents simultaneously, with legal noncast Aura attachment choices taken before the batch enters. Replay schema v8 and development pilot v5 support these interactions. See [checkpoint K](docs/DEVELOPMENT.md#m1-checkpoint-k--aura-copying-and-simultaneous-recursion). Historical coverage is 66/100 cards; strict preflight still rejects 34 unsupported slots.

## M1 checkpoint L — continuous effects

Starfield of Nyx, Boon of the Spirit Realm and Hallowed Haunting now support bounded continuous type/P/T layers, named counters and dynamic Spirit tokens. Effective battlefield types are separate from copiable definitions and used by combat, mana eligibility, death/entry triggers and populate. Replay schema v9 reports final effective characteristics. See [checkpoint L](docs/DEVELOPMENT.md#m1-checkpoint-l--continuous-effects-and-dynamic-characteristics). Historical coverage is 69/100 cards; strict preflight rejects the remaining 31. General continuous-effect dependencies and temporary effects remain unsupported.

## M1 checkpoint M — modal triggers and temporary effects

Felidar Retreat, Cacophony Unleashed and Destiny Spinner add stack-time modal choices, landfall, cast-dependent destruction, temporary animation and keyword effects, and bounded timestamp ordering with Starfield of Nyx. Replay schema v10 records the new state and events. See [checkpoint M](docs/DEVELOPMENT.md#m1-checkpoint-m--modal-triggers-and-temporary-effects). Historical coverage is 72/100 cards; 28 slots remain gated. Opposing counterspells, blocking and general continuous effects remain unimplemented.

## M1 checkpoint N — dynamic mana and casting costs

Mirari's Wake adds land-output-dependent mana bonuses and an anthem; Nyxborn Behemoth adds effective-type-based mana-value discounts, non-targeted sacrifice costs and temporary indestructibility. Replay schema v11 records locked spell costs and sacrifice choices. See [checkpoint N](docs/DEVELOPMENT.md#m1-checkpoint-n--dynamic-mana-and-casting-costs). Historical coverage is 74/100 physical cards; 26 slots remain gated. General instant-speed responses remain unsupported.

## M1 checkpoint O — Saga chapters

Four reviewed Saga handlers support entry and turn-based lore counters, simultaneous chapter triggers, final chapter sacrifice, fresh lore on reentry and copies, mixed token batches, and legendary keyword-bearing tokens. Replay schema v12 records chapter and lore events. See [checkpoint O](docs/DEVELOPMENT.md#m1-checkpoint-o--saga-chapters). Historical coverage is 77/100 physical cards; 23 remain gated. Opponent-dependent chapters and Helvault linked exile are explicitly constrained to the inert-opponent goldfish scope.

## M1 checkpoint P — linked duration exile

Battle at the Helvault can now choose a legal own permanent and track its exile until the original Saga object leaves. Grasp of Fate and Cast Out are authored for the inert-opponent solo scope; Cast Out adds fixed colored cycling. Replay schema v13 records live exile links and departure/return events. See [checkpoint P](docs/DEVELOPMENT.md#m1-checkpoint-p--linked-duration-exile). Historical coverage is 78/100 physical cards; 22 remain gated. Opponent ownership/targets, flash response windows and Oubliette phasing remain unsupported.

## M1 checkpoint Q — protection, hybrid mana and Equipment

Five additional reviewed handlers implement Greater Auramancy, Sterling Grove, Privileged Position, Heroic Intervention and Lightning Greaves. Shroud and hexproof distinguish own versus opposing targeting, Equipment uses fresh zone-object identity, and fixed two-color hybrid costs retain their alternative colored requirements. Replay schema v14 exposes keywords on all permanents. See [checkpoint Q](docs/DEVELOPMENT.md#m1-checkpoint-q--protection-hybrid-mana-and-equipment). Historical coverage is 83/100 physical cards; 17 remain gated. No opponent response windows or simulated defensive threat decisions yet.

## M1 checkpoint R — reanimation, library access and defensive mechanics

Six additional reviewed handlers cover Whip of Erebos, Courser of Kruphix, Doomwake Giant, Authority of the Consuls, Ghostly Prison and Sphere of Safety. Replay schema v15 records object-specific exile replacement and next-end-step triggers, revealed library information and static defensive queries. See [checkpoint R](docs/DEVELOPMENT.md#m1-checkpoint-r--reanimation-library-access-and-defensive-mechanics). Historical coverage is 89/100 physical cards; 11 remain gated. The four-player solo scope still represents opponents as inert: defensive queries do not simulate opposing creatures, attacks, or damage.

## M1 checkpoint S — paid mana and Composer (unmerged)

The branch adds sequential {1}-cost mana activations, a bounded paid-mana search, atomic payment validation, Composer's optional tapped hand placement and replay v16/development pilot v13. Synthetic regressions passed on Python 3.12 and 3.13. Real-card evidence digests, full-source tests and actual-deck smoke remain unverified because the original files could not be materialized in this session. See [checkpoint S](docs/DEVELOPMENT.md#m1-checkpoint-s--paid-mana-and-composer-draft-pr-actual-data-gate-pending). Do not interpret the proposed 91/100 coverage as validated.
