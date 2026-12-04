# Commander Simulator — development handoff

Updated 2026-12-03. Start here when moving to a fresh development conversation. This is a recovery guide, not a new product specification. The shared [GDD](GDD.md) v1.1 is authoritative for product requirements; actual repository code, tests and evidence are authoritative for implementation. Read [development history](DEVELOPMENT.md), [knowledge setup](KNOWLEDGE.md), [workflow](DEVELOPMENT_WORKFLOW.md) and [README](../README.md). Use [NEW_SESSION.md](NEW_SESSION.md) to resume. Do not rebuild from scratch.

## Quick start: current state and next action

Repository: https://github.com/DonathanDev/Commander_Simulator. Python 3.12+; no runtime third-party dependencies. Independent Godot-Kindling build is still a separate future effort using the same GDD and acceptance criteria.

- Stable gameplay baseline: R, merge e1c8d48020826ae55f0ac0d97b63d3cc4a1b2eb0 (PR #3). Main is 668fd63f9ab2204ca58b7e2938199edf2786add2 after documentation-only PR #4; no S gameplay has been merged.
- Active branch: m1-paid-mana-foundation; audited code head e4e77cecb7a4afd262a71a6f451f85df6db414ed, followed by handoff documentation. Main was incorporated via merge 99af45fdb6c632fbe20fe950327cbe0ced5e2489. Recheck live refs before writing.
- [Draft PR #5](https://github.com/DonathanDev/Commander_Simulator/pull/5) is open against main. PR workflow 47225395402 passed Python 3.12 and 3.13: 407 discovered, 392 passed, 15 skipped on each. The previous replay-version failure was corrected. Do not merge while actual-data validation is outstanding.
- R: historical full local suite 377 passed, default 363 passed +14 skipped; 82 handlers; 78/92 names including candidates, 77/88 unique canonical main+commander, 89/100 physical slots, 33/35 lands. These are historical, not current actual-data reruns.
- S: bounded paid-mana planner, atomic payment checks, Composer choice and threshold tests, replay v16, development pilot v13. Proposed 84 handlers and 91/100 physical slots are NOT certified. Default tests including exhaustive small-state and 41-source diagnostics passed.
- **Current blocker:** original three source files were found in Library with exact names/sizes, but the file layer refused authorized raw-byte materialization. No alternate original DB or attachment path was found. Local git clone also failed due DNS/network restriction; GitHub connector and CI worked. Reattach the three original files to a session with an executable local checkout. Do not substitute updated snapshots, fabricate hashes, commit bulk files, or merge S solely on default CI.
- Immediate next action: rebuild and verify original snapshot, run the full 407-test suite (including all 15 optional checks), independently compare digests, run strict audit and actual-data smoke trials. Repair any failure, recheck PR CI and merge #5 only once gates pass. Then continue Calix and remaining mechanics.

## Recovery checklist (execute, don't just summarize)

1. Inspect live main and S heads and compare; review the nine-file code diff, latest CI, and existing tests. Use local checkout or available GitHub connector. Do not assume earlier container or subagents survive.
2. Recover original source data (below); rebuild SQLite; check source revision and CR hash. Recompute both proposed card evidence digests from actual records. Never invent a hash or change evidence to pass a test.
3. Audit and repair the actual handlers and the appended test in tests/test_curated.py; run the default suite and the full suite with MTG_KNOWLEDGE_DB. Verify test discovery and skip counts. Add focused synthetic edge cases, run real-data tests and smoke trials.
4. Audit mana planner correctness, replay schema/pilot version and performance. Preserve existing free-source fast path. Correct any failures; keep unsupported scope explicit.
5. Update README/DEVELOPMENT with verified results, open PR against main, notify user, check Python 3.12/3.13 PR CI and merge with regular merge commit and expected head SHA. Verify main. Update this handoff when status changes.
6. Continue into Calix and remaining mechanics or M2 groundwork as appropriate. Only stop for a meaningful completed milestone, significant decision, genuine blocker or actual execution limit.

## Knowledge data recovery

Exact names and sizes of uploads located in the preceding conversation on 2026-12-03:
- oracle-cards-20261202220203.jsonl — 211,784,383 bytes
- rulings-20261202220033.jsonl — 26,839,804 bytes
- Magic The Gathering Comprehensive R.txt — 985,608 bytes

Search Project/conversation files and Library by exact filename if not mounted. Check actual bytes before accessing a sandbox path. These were conversation uploads; availability in a new conversation is not guaranteed. If unavailable, request the three original files, or recover them from the earlier chat. Do not substitute newer online dumps without a versioning decision. Do not commit bulk data, SQLite or credentials; keep Git ignore policy. Original generated DB path data/processed/mtg_knowledge.db (146,644,992 bytes at M0.5). Historical source revision ea98ec5efbbdba2f54f858bff4c2de68ccad82cef5e5a6c7a14681fedeceebc8; CR effective 2026-11-06, SHA-256 246474f2a742c142225cb82e72ce3e9987e6e5602a3817a859b0c2757f83d360. See KNOWLEDGE.md for exact contract. Knowledge is read-only evidence, never executable rules.

From repository root, with files in data/raw:

```sh
python -m pip install -e .
python -m commander_simulator.knowledge build --cards data/raw/oracle-cards-20261202220203.jsonl --rulings data/raw/rulings-20261202220033.jsonl --rules "data/raw/Magic The Gathering Comprehensive R.txt" --database data/processed/mtg_knowledge.db
python -m commander_simulator.knowledge stats --database data/processed/mtg_knowledge.db
python -m commander_simulator.knowledge card "Sungrass Prairie" --database data/processed/mtg_knowledge.db
python -m commander_simulator.knowledge card "Composer of Spring" --database data/processed/mtg_knowledge.db
PYTHONPATH=src python -m unittest discover -s tests -q
PYTHONPATH=src MTG_KNOWLEDGE_DB=data/processed/mtg_knowledge.db python -m unittest discover -s tests -q
PYTHONPATH=src python -m commander_simulator.curated --database data/processed/mtg_knowledge.db --deck examples/anikthea-canonical.txt
PYTHONPATH=src python -m commander_simulator.curated --database data/processed/mtg_knowledge.db --deck examples/anikthea-reanimation-smoke.txt --run --combat --seed 42
```

Commands are POSIX shell syntax; adapt environment variables for Windows. Strict canonical --run --combat --seed 42 should reject until every main/commander card supported (exit 2); candidate swaps do not bypass coverage. Historical R smoke: 50 seeds 0–49, 8 turns, combat, 512 diagnostic token cap, 12s per trial, four workers: 47 horizon, 1 deckout, 2 cap, no timeouts/review. Reproduce before treating as current results. Production cap 8192. Smoke deck deliberately modified, not a real-deck performance estimate.

## Architecture map and invariants

All paths below relative to src/commander_simulator unless stated otherwise.

| Module | Responsibilities |
|---|---|
| engine.py | Game, legal_actions, execute, sources, casting_cost, stack resolution, phase events, entry/departure batches, trigger discovery, state-based actions, replay and metrics |
| game_state.py | zones, stable instance IDs, zone_versions, permanent state, life, mana pool, turn/phase |
| mana.py | ManaCost, ManaSource, Activation, Payment, deterministic plan_payment |
| behaviors.py | validated Behavior, EffectSpec, TriggerSpec, ActivationSpec, TokenSpec, Aura/land/animation descriptors |
| characteristics.py | effective types, keywords, P/T, bounded layers 4/6/7a/b/c, temporary timestamps, equipment |
| events.py | immutable rules events and stack items with source/subject identity |
| pilot.py | DevelopmentPilot heuristics, not legality or optimal play |
| curated.py, curated_manifest.json | reviewed behaviors, evidence_digest, strict coverage promotion; build_curated(repository,names,commander) returns catalog, behaviors, audit, source_revision |
| knowledge/ | import and query pinned Oracle/rulings/CR, metadata_only adapter, bounded evidence packets |
| tests/ (root) | mechanics, integration, actual-source tests, regression and replay fixtures |
| examples/ (root) | canonical deck, candidate swaps, diagnostic smoke decks |

Rules invariants: deterministic seeds/fixed order and versioned replay; distinguish legal actions from pilot choices; zone_versions distinguish fresh objects; phasing must preserve identity; replacement before actual event and trigger discovery; simultaneous batches snapshot pre-event effects; state-based actions fixed point before priority; deferred triggers after SBA; actual source evidence plus reviewed executable behavior required to promote coverage. No model-generated rulings at runtime. Never silently approximate unsupported cards. Solo four-player model has three inert opponents, automatic stack passes and optionally unblocked combat; no actual adversarial pressure, full priority windows or competitive win rates.

Existing mechanics: London mulligans, conditional entry/shocks/reveal/bounce/scry/cycling, search and land Auras, commander tax, fixed/hybrid mana, dynamic discounts, token multipliers and simultaneous copying, populate, graveyard/recursion/mass return, continuous characteristics/temporary effects, Saga chapters, linked exile, shroud/hexproof/indestructible, equipment and sacrifice tutors, Whip delayed exile/replacement, Courser revealed top land plays and lifegain, bounded defensive queries. R defensive queries do not invent opponents' permanents, mana or attacks.

## Checkpoint S code audit (important)

S remains provisional pending pinned-source validation. Public card text corroborates the authored Sungrass Prairie paid-only ability ({1}, {T}: add {G}{W}); it has no independent {C} ability. See https://mtg.wtf/card/fic/428/Sungrass-Prairie. The published Composer text confirms optional tapped land placement, or a creature/land at six or more enchantments: https://mtg.wtf/card/cmm/769/Composer-of-Spring. These public lookups are NOT the pinned source revision and do not certify fingerprints.

- ManaSource.paid_options and Activation.input_mana represent generic {1} costs only. Paid planner caps irrelevant surplus per color by cost demand plus remaining paid activations, retains exact winning vectors, prunes dominated free prefixes, and explores legal paid source sequences. Each source is tapped at most once; no self-financing/circular bootstrap. Free-only fast path unchanged.
- Game.sources expands intrinsic land types, Wake echoes and Aura bonuses for free and paid abilities separately. Game._pay_mana validates inputs/outputs/remaining/spent before mutation, records activation-cost and activation events, and counts activation inputs in mana_spent.
- Composer counts effective enchantments on resolution; valid land/creature hand choices may be declined. Placement enters tapped, not cast or played as a land, and produces applicable ETBs. Development pilot v13 prioritizes land until four lands, then creatures, and declines duplicate legendary names; seedless paid-only lands receive a lower land-drop score. These are heuristics, not legality or optimal play.
- Replay schema v16, checkpoint label M1-paid-mana. Prior reproducibility regression now checks both schema and pilot.
- Proposed manifest hashes from 7ca35ce are unchanged and unverified. Optional test_actual_prairie_and_composer explicitly asserts exact source revision, CR checksum and recomputes evidence_digest from repository.card(name) for both cards. It also checks the paid-only Oracle line and Composer threshold wording. Coverage assertions now include names, unique cards, physical slots and lands; these expected results are not measured until the actual suite runs.
- New regression evidence: 240 randomized exhaustive small-state payment comparisons, a 41-source diagnostic (three plans, 0.198545s on Python 3.12 and 0.096042s on Python 3.13 in PR CI), paid-only/free dual sources, floating inputs, stacked riders and Dryad-like basic types, malformed/atomic vectors, choice timing, below/exactly six, decline, noncast entry, self/other and simultaneous copies, trigger persistence after source departure. These are synthetic tests, not actual-deck throughput. Full actual-data smoke, card-specific rulings and remaining interactions need validation.

### S commit trail (all on active branch before handoff)
- 2f767eec1ff74a848fc2dc23a3207ad51deda37b solver
- 3fb3e3441bfadad66109140762b70f679cbd0e77 seven pure tests (CI 47204537404 success)
- 24a251673aa551426c5bbc13e6174056fdb594ae behavior
- 1ecec7ba15a588e96e0ac0f1e210ea28aaa75043 engine
- 10871a928e1a7e13bc2dfaeaa4973cbeb39cf79e pilot
- a90e5e0e4086802235afe8d641f84aca6826d025 four engine tests (CI 47205120439 success)
- 9337a370e2b3249d8b1ef4704eeb6de34a3a6c71 two handlers
- f365b48404b13f89e6e84eee14ff345c7e94ca45 composer effect definition
- 3664f41877eefde9f3e9a58ac4378e18dccfa6dd resolution
- 7ca35ce0dda1390da77cc42378a2b62f372c4084 proposed evidence (CI 47208907899 success)
- 01e880d69b881f0de1c226bd4b3b5ba0ca2ccf19 expected coverage
- de53676d572a94e4516b6c7549788cb051e90efd actual-source test (CI 47209085017 success)

### S recovery commits (current session)
- 99af45fdb6c632fbe20fe950327cbe0ced5e2489 incorporated documentation-only main.
- fc061dec815308963c1bd93c0a5cc69de389b188 bounded search and atomic payment vectors.
- 76ef077b0eb1e41ed6558378fc14fbede32689c5 exhaustive and wide-board regressions.
- b3b1854f3c483371a4b611a9927ffd30b8e64723 Composer pilot and replay v16; CI exposed a stale replay assertion.
- db572d3494e475cb24861738ddd71636b67058e0 corrected replay assertion, pinned verification and pilot policy; both push jobs passed (387 passed, 15 skipped).
- e4e77cecb7a4afd262a71a6f451f85df6db414ed stacked riders, paid-only land and output validation; both PR jobs passed (392 passed, 15 skipped).

### Historical anchors
R c688bf3742cb51bda75fda4dddb18ed2fa67b02e; Q c824cd858c32ee78cdfce7135701336dbcf4cf95; P 5e1ae68f2fe88630bec7c10f12707a01c0290b38; O 15921d0fd1a41bc6571ba414bfa212cb9c8217bd; N 8f818f4b8783a2f92f5b438727aa101903711ff2; M ad1751e2364bebaddee1cae8e5483bec8ca7d0db; L 23d1833286aab179185ed1d3157ab11cd786a51d; K 110f533dd1060af58b00bf7722f9e1c85eb67403; J 759f80675e3639b72689d96da221ef6f85056267; I 1b8e571a88e05f8767349cfd04a7056d86515317; H cc502d569c519971ca7d503c289836369fd48222; knowledge 3270e0472bddfd3045b8ad576d79140868680dbd. Detailed per-checkpoint tests and mechanics in DEVELOPMENT.md.

## Remaining cards and sequencing

Eleven unsupported in R; verify against canonical file and actual audit. S attempts Prairie and Composer. Remaining: Exotic Orchard (actual opponent mana colors, never guess); Calix, Guided by Fate (targeted counters, combat damage, nonlegendary enchantment copy, shared once-per-turn ability); Demon of Fate's Design (life payment alternative cost and other printed abilities); Weaver of Harmony (copy eligible stack abilities and other printed effects); Assassin's Trophy, Path to Exile, Swords to Plowshares (targeted removal with controller/owner consequences); Oubliette (phasing incl attachments and duration); Clever Concealment (convoke and multi-target phasing). Verify exact Oracle for all before implementation. Implement independent mechanics first; opponent-specific scope may need a deliberate milestone adjustment. No fake full-deck support.

## Product roadmap and benchmark context

M0 opening sampler/import done; M0.5 pinned data done; M1 rules in progress. GDD gate definitions prevail: M2 first deck coverage, batch metrics, paired swaps and replay exports; M3 GUI; M4 opponent pressure; M5 broader decks. M2 should report engine establishment, mana, draw/ramp, board and damage metrics, card-level stats, matched-slot swaps, denominators and uncertainty. No goldfish win rate. The primary historical Anikthea deck is Abzan enchantress/recursion/tokens, not commander-dependent; user reported 2048 tokens yet lost before next turn, so survival and conversion matter. Social bracket 3–4, 7–12 turn preference, no intentional infinite combos; don't hardcode these into universal rules. Other benchmark archetypes Doran, Ureni, Azula/Neera, Tifa Duel Commander require actual user lists. Python and Godot share GDD fixtures/weights (correctness 30, reproducibility 15, statistics 15, maintainability 15, UX 15, runtime/friction 10); don't compare mock UI with working backend. GDD dark gray/teal/gold, 1280x800 reference, 1024x640 minimum, performance targets and acceptance gates remain authoritative.

## Operating notes

Use [DEVELOPMENT_WORKFLOW.md](DEVELOPMENT_WORKFLOW.md) as standing owner-approved workflow; [NEW_SESSION.md](NEW_SESSION.md) is the copyable kickoff prompt. Update handoff at major transitions. Earlier session had no subagent capability in later turns, so check availability rather than assuming. Local runtime may need reconstruction; no background promises. Report precise blockers, decisions and evidence boundaries. The user does not want repeated short turns ending at intermediate commits.
