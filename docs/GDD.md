# Commander Simulator — Game and Product Design Document
Version 1.1 — December 2, 2026 — common specification for Python and Godot-Kindling.

## 1. Product vision
Build an offline-first deck-testing laboratory for Commander players. Answer: **Does this deck consistently execute its intended plan, and how do deck changes affect that performance?** Pilot a deck under explicit rules and assumptions, replay meaningful choices, and compare hundreds or thousands of trials. The tool is an original analysis utility, not a multiplayer game client, a card-game reproduction, a marketplace or a tournament win predictor.

The primary user favors social Commander, robust engines, dramatic non-infinite payoffs, and target wins around turns 7–12. Support other combat, spellslinger, landfall, artifact, graveyard, control and fast strategies without hardcoding any commander into the general engine.

Design pillars:
- Evidence: actual executed trials; counts, denominators, uncertainty and limitations visible.
- Explainability: inspect why a pilot chose an action; reproduce any sample.
- Correctness within declared scope: legal mana and timing, explicit unsupported mechanics.
- Fair comparisons: same inputs, matched initial random draws, same model.
- User control: adjustable pilot and pressure, not an opaque power score.
- Independence: core simulation separated from presentation, statistics and storage.

Non-goals: full comprehensive rules coverage, online play, matchmaking, monetization, every printed card on day one, or predicting real multiplayer win rates. No official card art, assets or reproduced proprietary interface. Use original text-based neutral representations. No account or paid API required.

## 2. Independent builds
A: Python 3.12+ packaged core with CLI, JSON/CSV, tests, optional UI later. Start standard library; add dependencies only when useful. B: Godot-Kindling desktop application with GDScript or C# core, original graphical workspace and headless execution. Neither calls the other's implementation. Both use the same versioned deck fixtures, rule references, policy configuration, expected test states and report contracts. Separate repositories/branches. Evaluate working functionality before polish. Cross-language RNGs need not generate identical sequences unless an explicit shared algorithm is implemented; inject fixed draw orders for cross-engine conformance.

## 3. Core loop and user workflows
Import → validate → configure → run → inspect → replay → compare → revise.
1. Paste a Moxfield export. View commander, 99-card library, swap candidates, counts, colors, unresolved cards and unsupported effects.
2. Choose deck version, turn limit (default 8), seed, games (100/1,000/5,000/10,000/custom), mulligan policy, pilot and scenario.
3. Run with progress, cancellation and partial-results status.
4. Inspect T1–T8 trends in mana, draws, board, engines, protection and stalled hands.
5. Open an outlier and step through draws, actions, payments, triggers and decisions.
6. Make a variant (e.g., Courser of Kruphix → Overgrowth), run matched trials, view deltas and uncertainty.
7. Export result and replay inputs; retain original deck.
8. Adjust pressure/strategy later and repeat.

## 4. Scope
M0 Foundation: package/repo, importer, validation, deterministic opening trials and tests. Not full goldfishing.
M0.5 Knowledge foundation: local versioned Oracle cards, card rulings, Comprehensive Rules and glossary indexed in a shared SQLite schema. Exact identity audit, bounded evidence retrieval, source checksums, strict metadata-only coverage. See [Knowledge snapshot contract](KNOWLEDGE.md).
M1 Core: legal actions, colored mana, turns, land choices, early spells, engine triggers, commander and recursion subset, event log and coverage policy.
M2 MVP: complete relevant Anikthea behaviors or explicit approved limitations; batches, replay, stats, sideboard variants, JSON/CSV, headless. Kindling UI functional; Python CLI sufficient.
M3 Presentation: original graphical workspace, charts, drill-down, accessibility.
M4 Pressure: deterministic scripted events and transparent stochastic profiles, protection, threat assessment and recovery.
M5 Expansion: broader card catalog, additional decks/formats, manual exploration, opponent agents and optional learned pilots.
Do not call M0 a complete simulator or claim M2 if metrics rely on unmodeled abilities. Do not advance gates merely because screens render.

## 5. Rules and fidelity
Normative reference: https://magic.wizards.com/en/rules ; format reference https://magic.wizards.com/en/formats/commander ; London mulligan https://magic.wizards.com/en/news/announcements/london-mulligan-2019-06-03 . Pin rule revision and card-data version in every run. Recheck rules and card metadata when adding behaviors, rather than relying on prior chat descriptions.

Default: four-player Commander abstraction with one actual pilot; 40 life, 100 total cards including commander (99 shuffled for single commander), singleton except permitted exceptions, color identity validation when metadata exists. Commander starts in command zone; recasts from that zone add two generic for each prior cast there. Distinguish command zone return from exile, graveyard and phasing. Additional commander configurations and 1v1/Duel Commander have separate rules profiles and are not assumed supported.
- Multiplayer London mulligan: redraw seven from reshuffled deck; first free, then bottom one per paid mulligan on keeping. No Vancouver scry. Keep/bottom decisions logged. Turn 1 includes a draw in multiplayer.
- Phases: untap, upkeep, draw, main 1, combat, main 2, end, cleanup. Model other turns when supported triggers need them. Default stop at end of T8, adjustable 1–20 initially. Record all turns; highlight T3, T5–8.
- One normal land play per own turn; extra allowances separately tracked. Land play is not casting. Tapped sources unavailable; pool empties at phase/step boundaries. Summoning sickness for applicable tap/attack actions. Correct color/ability restrictions.
- Separate cast, ETB, attack, landfall, upkeep, draw, discard, resolution and zone events. Distinguish targeted and untargeted effects; costs and legal targets before action. State-based cleanup, optional triggers, replacement effects, timing and temporary effects within covered scope.
- Do not assume tokens were cast; simultaneous token entries may trigger multiple abilities. Replacement doublers apply once each to eligible event. Enchantment creature tokens count as both types. Do not treat noncreature tokens as legal populate copies.
- Full priority and stack interactions are beyond initial scope; implement ordering needed for covered triggers. Mark unsupported effects. Strict mode fails preflight or stops on unsupported behavior; exploratory mode flags approximations/skips and metrics affected. No unknown card silently playable as vanilla.
- Stop outcomes: horizon, deck-out, actual modeled lethal, user cancel, unsupported, or action/trigger cap. A goldfish survival is not victory. Do not equate total power with available attacks or win rate.

## 6. Architecture and domain
Suggested modules: cards (immutable definitions, source/coverage), importers (text and diagnostics), deck (versions, quantities, swaps), rules/engine (legality, cost solver, state transitions), game (mutable state, zones, mana), pilot (mulligan and scoring), opponents (pressure), reporting (events, aggregation, replay), application (orchestration), UI/CLI (adapters). Dependencies point inward; engine never imports UI. Avoid coupling to Anikthea-specific names. Declarative behaviors or vetted handlers, no arbitrary code loaded from external data.

Unique runtime instance IDs for each physical card/token; canonical definition IDs for correlation. Board object tracks controller, owner, tapped, control history, counters, attachments, temporary effects, token/copy characteristics. Large homogeneous token groups can be compactly represented, but retain correct distinct-target behavior. Use checked integer counts; never silently overflow.

Shared reference layer: both implementations may independently read the same SQLite schema 1 generated from pinned local Scryfall Oracle Cards, Rulings and Wizards Comprehensive Rules files. Store source filenames, hashes and rule effective date; separate Oracle identities from printing/face names. Keep reference facts apart from executable definitions. Support exact numbered rules, hierarchy, glossary and bounded lexical evidence packets with card rulings and provenance. The repository does not adjudicate a game, execute imported text or mark a card supported. Unsupported cases must stop or request review; reviewed interactions should eventually be stored alongside versioned evidence and tests, not automatically promoted by model output. Do not require the full corpus in CI; use original small fixtures. See [KNOWLEDGE.md](KNOWLEDGE.md) for the interoperable schema and CLI.

Versioned JSON contracts (schema_version=1, UTF-8; fields below define semantic interchange):
- Deck: deck_id, name, format, commanders[], main[], candidates[]; entries card_id/name/quantity; original input, deck digest, parent_id and swaps for variants.
- Card definition: card_id, name, faces[], mana_cost (structured symbols and generic), mana_value, colors[], color_identity[], types[], subtypes[], supertypes[], keywords[], roles[], abilities[], coverage, source_revision. Distinguish logical card ID from printing ID and mana value from payable cost.
- Ability: ability_id, kind (static/triggered/activated/spell/replacement), trigger, conditions, costs, targets, effects[], duration, limits, coverage. Validate effect operations, no eval. Metadata for pilot is separate from rule execution.
- Run manifest: run_id, deck_digest, card_data_digest, rules_version, engine_version, pilot_id/version/config, scenario_id/parameters, seed, trial_count, turn_limit, coverage_policy, status, elapsed_ms.
- Trial: trial_id, trial_seed, fixed_draw_order if supplied, opening_hand, mulligans, snapshots[], events[] (sample or full), outcome, coverage_warnings[].
- Event: sequence, trial_id, turn, step, kind, actor_id, source_id, target_ids[], payload, reason, optional state_digest. Events drive reporting.
- Snapshot: turn, life, hand_size, library_size, lands, mana_capacity, mana_spent, available_colors, draw_engines, extra_draws, permanents, enchantments, creatures, tokens, attack_ready_power, commander_casts, protection_ready, unsupported_events.
- Comparison: manifests, swaps, matched per-trial delta distributions, sample count, interval, exclusions and warnings.
- Export JSON lossless, CSV flat per trial/turn, optional Markdown/HTML summary. Version headers, defined units. Store seeds, configuration and data digests.

Card metadata integration: use an authorized source such as Scryfall (https://scryfall.com/docs/api) only as permitted, follow current terms/rate limits, cache locally, no network calls per trial. Surface missing names and ambiguous printings. Store data revision and legalities. Do not relicense third-party data/art under project MIT; avoid bundling artwork. Start with synthetic original fixtures and curated tested behavior definitions, progressively add user deck data.

## 7. Import, deck editing, and legality
Accept quantity + name including punctuation, optional set/collector/foil suffix, Commander/Mainboard/Sideboard/Maybeboard sections. Allow explicit user designation for unlabelled commander. Never guess silently. Preserve original, resolve printing variants with catalog, report line-level malformed quantity/name. Main/commander/candidates counts separate. Validate count, identity, singleton and exceptions against versioned metadata. Unknown legality is unverified, not legal. Candidate pool is not an official Commander sideboard. Swap equal counts, never mutate baseline. Save variants with parent, label, swap list; allow multi-card and batch swaps. Rule profiles may specify no Game Changers, no infinite combos and target turn 7+ for modified bracket 3. Report known conflicts; do not claim exhaustive combo detection or current legality without verified data.

## 8. Simulation engine
Initialize library, command zone, life and config; shuffle or load fixed order; London mulligan; turn loop; emit phase events/action choices; execute until pass, resolve supported combat/cleanup; apply pressure at configured timing; snapshot; check invariants and outcomes.
Randomness: one stream per trial, separate substreams for draws, policy ties and pressure; stable tie-breaks and sorting. Store seed derivation and algorithm/version. Reproduce given engine/data/config/seed. Use fixed explicit draw orders for cross-language assertions. Optional common PCG32/Fisher–Yates later with documented unbiased bounded draws. Pair variants by stable slot IDs, replacing card in same slot and using same initial permutations; subsequent legal searches/different actions may diverge; record this. Do not imply matching seeds guarantee every draw remains matched.
Mana solver: each source has possible legal activations, amounts, colors, conditions and cost. Solve color requirements and generic remainder using legal combinations; preserve scarce colors and next-turn opportunities; consider untapped land sequencing. Support hybrid, alternate, variable costs only with tested implementation. Generic reducers do not erase colored pips unless rule explicitly permits. Searches obey eligible basic types, tapped state, shuffle. Auras attach legally; losing target land affects mana. Capacity means mutually compatible legal activations, measured before spending at specified phase.
Trigger system: event dispatch, eligibility, replacement application, targets, optional choices and limits; separate cast from ETB and token copies. Saga chapter timing, sacrifices, recursion and legend rule as coverage expands. Cap actions per turn (e.g. 300), trigger processing and memory; flag exceeded caps instead of treating truncated simulation as success.

## 9. Heuristic pilot
Generate legal actions in engine, score in pilot based on visible state, phase, resources, synergy and strategy; select best with deterministic tie break. Can pass. No hidden library order or opponent hand cheating. Log selected action, top alternatives, score components and reason.
- Keep heuristic configurable: 2–4 lands, appropriate colors, early ramp/engine; floor five cards default; separately report free redo. Bottom weak or redundant cards while preserving needed colors and plays.
- Early: land development, cheap colored ramp, cheap draw/filter, commander-independent engine.
- Mid: sequence draw before enchantments/spells where useful; ramp into multiple spells, choose durable engines; maintain protection if pressure calls for it; commander only when useful.
- Late: convert board into attack-ready or noncombat reach; avoid overextension; use recursion, hold relevant protection if modeled.
- Roles (ramp/draw/enchantment/token/copy/removal/protection/payoff) are multi-label; synergy and rules specified separately. Profiles: balanced, ramp/economy, value, aggressive, cautious, user-adjustable Sean preferences. Do not bias the model to confirm favorite cards. Add learning only after deterministic rules and explainability. Decision satisfaction is subjective; no fabricated objective power/impact score.
Later: manually branch replay at visible state, choose alternate action, simulate from it, compare divergence.

## 10. Opponent-pressure roadmap
Start with events, not three fully simulated decks. Configurable turn-cycle probabilities and magnitudes for spot creature/enchantment removal, counters, destroy/exile/-X wipes, graveyard hate, burn/life loss, combat/blockers. Profiles: aggro, midrange, control, spell/pinger. Preset values explicitly illustrative, not empirical meta rates. Include alternative target players, withheld/wasted events. Do not assume all opponents target pilot. Threat scoring uses visible draw/mana multipliers, imminent attack-ready/next-turn power, payoff, protection and archetype affinity; dynamic escalation when board becomes scary.
Distinguish shroud and hexproof, indestructibility and exile, phasing and life protection; attack taxes do not prevent burn, unblockable attackers still pay applicable tax. No imaginary removal success with no legal target in goldfish. Report legal readiness separately. Counter and instant timing only when modeled. Use pressure RNG independent from deck draw RNG.
Benchmarks:
- control goldfish (no pressure);
- fixed targeted creature removal after T2/3;
- fixed destroy-creature wipe after T5;
- fixed broader exile after T5;
- graveyard hate before commander recursion;
- two pingers plus enchantment control: sparse combat, noncombat damage and targeted disruption;
- threat threshold: focus pilot once board poses configured visible danger; test survival through next turn cycle.
Metrics: scenario-conditioned survival, engines lost, protection used, recovery time, life, ready-to-convert board. Never translate to actual win probability. Later opponents get resource development and independent action generation, interact with each other, respect shared game rules; modeled victory only when supported.

## 11. Metrics, analysis, and A/B experiments
Per-turn mean, median, p10/p25/p75/p90, rates and denominators. Default T8 horizon; include T6/T7 for consistency. Separate diagnostics for censored/dead/truncated trials.
- Opening land count, color access, initial keep/free redraw/final hand size, mulligan reasons.
- Missed land drops, actual lands, untapped sources/colors, mana capacity (start-of-main snapshot), spent/unused mana, ramp timing, color-constrained legal actions.
- First active repeatable draw engine, time to first extra draw, engine count, cumulative extra draws excluding normal turn draw and card selection, life gained.
- Commander first attempted cast, resolved, recasts/tax, board development without commander.
- Enchantments, creatures, token groups/count, attack-ready power vs total power, noncombat damage/loss where modeled, protection in play vs payable instant.
- Stall definition: turn 4+ no legal proactive action despite cards in hand. Distinguish strategic pass, lack of target and lack of mana. Stranded definition: seen but uncast by horizon; not automatically poor.
- Per-card seen, conditional cast rate, cast turn, turns held, attributable draws/mana/life/tokens, when illegal or skipped. Attribution not causal proof.
- A/B: equal settings and seeds; match initial slot permutations; paired deltas, rates in percentage points, paired confidence intervals (bootstrap or standard error), sample size and exclusions. Display uncertainty and inconclusive findings. Separate mean/median for explosive outliers. Show caps and exclusions. Avoid rankings based on tiny noise or model omissions.
- Replay selected median, slow, explosive and random samples. Store exact seeds for all. No example percentages presented as actual results.

## 12. UI/UX (Kindling and future Python UI)
Original analytical workspace; dark charcoal neutral panels, restrained teal selection and muted gold highlights; readable contrast and keyboard access, color not sole signal. Resizable 1280x800 reference, usable at 1024x640. Text-based card rows, distinct from official card artwork or existing client layouts. No game art or soundtrack needed; optional restrained animation and reduced motion.
Screens:
1. Home: recent decks/runs, import, quick start, coverage legend.
2. Import/editor: paste/file input, counts, commander selector, line-linked errors, sortable name/type/cost/role/coverage table, candidate pool, create variant. Original retained.
3. Run setup: deck(s), turn count, trial count, seed, pilot, opening policy, scenario/pressure parameters, strict/exploratory, warnings, measured runtime estimate.
4. Running: actual progress completed/total, elapsed, cancel, partial status; UI remains responsive.
5. Results: manifest and coverage visible, KPI row, per-turn trend with percentiles, distribution charts, sortable card table (denominators), drill into game. No fake charts/sample results mistaken for real.
6. Replay: turn/step timeline left, board summary center (zones, tapped/sick/counters, grouped tokens), hand/mana/decision log right. Step, back, jump turn/event, pause/autoplay, seed, export. Large boards grouped/virtualized, no per-token scene nodes.
7. Compare: baseline/variants, candidate swaps, paired run, delta table, distribution overlays and paired replays, uncertainty and sign conventions.
8. Model settings: catalog/digests, unsupported/approximate mechanics, pressure, policy, reset/export config; authoring later.
Empty/loading/error states: clear import help and unknown metadata panel; no inert controls; cancellation and failures retain partial labeled results. Local-only by default. Accessibility labels, tab order, responsive panes. Use original app look rather than copying a specific product.

## 13. Reliability, security and performance
Headless invocation accepts explicit config/deck/seed, writes machine-readable results, nonzero exit on invalid run. UI uses same engine. Target 100 simple trials <2 seconds, stretch 10,000 simple trials <60 seconds on a documented typical development machine; measure before claiming. Prioritize correctness. Batch and stream aggregates; bound logs (20 diverse full traces plus seeds by default), optional full logs. Cancel between trials; guard loops and token/event growth. Invariants: nontoken card conservation, unique instance IDs, nonnegative mana, legal payment, no extra land plays, no duplicate active zone instance, consistent counters, no extra draws after loss. Store versions and state digests; timestamps excluded from determinism. Atomic writes where appropriate. Avoid arbitrary code execution from imports, path traversal and secret/personal leakage. No background upload. Tests offline and deterministic.

## 14. Shared acceptance tests
Synthetic fixtures use original names and authored behavior definitions; fixed draw order, state, action and expected result. These are tests, not measured performance.
| ID | Fixture | Expected |
|---|---|---|
| F01 | 99 main + commander + 4 candidates | 99 shuffled; candidates excluded |
| F02 | reject seven twice, first free | keep six after bottom one; library 93 |
| F03 | first turn multiplayer, keep seven | eight before main |
| F04 | tapped dual + untapped green basic | only green payable |
| F05 | 5-cost with W/G/B pips, five green | illegal; correct 3 colors + 2 generic legal |
| F06 | new mana creature with tap ability | unavailable without haste |
| F07 | generic reduction on 1GW | pay GW, not G or W removed |
| F08 | two cast-draw sources, one enchantment cast | two extra draws; resolution distinct |
| F09 | one ETB source, two enchantment tokens | two existing-source ETBs; no cast |
| F10 | 11 doubling replacements, one token | 2,048 tokens |
| F11 | populate with creature/noncreature tokens | only creature token eligible |
| F12 | cleanup hand 8, maximum 7 | discard one; library unchanged |
| F13 | commander previously cast twice from command zone | +4 generic |
| F14 | targeted removal with no opponent target | not legal, no free value |
| F15 | same settings/seed/version | same trace (excluding timing) |
| F16 | replacement inherits slot, fixed permutation | unchanged other initial slots |
| F17 | unsupported behavior | strict abort, exploratory explicit warning |
| F18 | destroy-creature wipe | noncreature enchantment survives |
| F19 | player damage with attack tax | tax does not prevent noncombat damage |
| F20 | action cap | truncated, never victory |

Real benchmark decks:
1. Anikthea: Abzan enchantress/token/recursion. Cover Sythis, Sanctum Weaver, cast and ETB draw, Composer land deployment, aura ramp, commander non-Aura enchantment recursion, doubling/populate, sagas, phasing. Historical export tagged; verify count; later updates separate. Compare Courser→Overgrowth, Battle for Bretagard→Overgrowth, Courser→Wolfwillow Haven, Composer→Kodama's Reach, Battle→Grim Guardian. Assess reach/board conversion as well as velocity; Grim Guardian may be valuable without combat, not automatically win-more. No predetermined winner.
2. Doran: toughness/combat; effective damage vs printed power.
3. Ureni: dragons/ramp, commander dependence under delay/removal.
4. Azula or Neera: spellslinger/chaos; cast ordering.
5. Tifa Duel Commander: separate rules profile, landfall/combat.
User supplies current lists for 2–5. No invented decks or stale substitutions. Coverage target is relevant metrics for first benchmark, with explicit omissions. No precise card-level conclusions when key ability unsupported.

## 15. Development gates and deliverables
Gate 1A/M0: package, schema, importer, opening sampler, tests, CLI/headless and documented example. Gate 1A.5/M0.5: reproducible offline knowledge import, exact identity audit, provenance, indexed rule retrieval and metadata-only enforcement. Gate 1B/M1: deterministic turn engine and replay, colored costs, land sequencing, core triggers; F01–09/F12–15/F17 where applicable. Gate 1C/M2: first deck coverage, batch/stats, paired swaps, replay/exports, F10/11/16/20, actual run results. Gate 2/M3: original visual polish, keyboard and display, interactive replay, charts; engine unchanged. Gate 3/M4: pressure presets, protection, recovery, F18–19 and sensitivity analysis. Gate 4/M5: additional decks, manual branching, profiling and expanded rules. At every gate deliver a working executable, tests, example run, changelog, limitations and next scope. If unable, mark feature unavailable rather than output mock behavior.
For Kindling: treat this as desktop utility; begin Gate 1A, then 1B and 1C. Do not spend time on branded visual assets. Defer opponents and advanced UI polish until data actually flows.

## 16. Evaluating the two builds
Same decks, fixed fixture orders, model coverage, horizon and scenario. Keep a development log. Rate each criterion 0–5, multiply by weight/5; evidence required. Critical correctness failure blocks choice independent of score.
| Criterion | Weight | Measure |
|---|---:|---|
| Correctness and coverage | 30 | passed fixtures, coverage audit |
| Reproducibility and explanation | 15 | identical traces, understandable log |
| Statistical usefulness | 15 | definitions, matched comparison, uncertainty |
| Extensibility/maintainability | 15 | effort to add mechanic |
| UX | 15 | import/run/replay/compare walkthrough |
| Runtime/development friction | 10 | measured hardware throughput and effort |
Choose at M2 for base workflow; reassess at M4. Do not compare a high-fidelity backend to mock UI on aesthetics alone.

## 17. Risks and decisions
Scope explosion, incorrect pilot bias, false statistical precision, token growth, catalog drift, Godot render-thread load and stale versions. Mitigate with explicit coverage, traces, fixtures, bounded processing, caches and independent engines. Open choices: final name, optional Python GUI framework, authorized data distribution, simulation/report persistence backend (JSON first; SQLite selected for reference facts), default pressure settings, wider formats. New original project code follows existing MIT license unless changed by owner; card data/assets separate. Prior chat estimates are not a reproducible baseline; rerun honestly. This design is a living specification: update version when semantics change.
