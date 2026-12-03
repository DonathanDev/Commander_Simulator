# Local knowledge snapshot — M0.5

The SQLite database is an offline, read-only reference for both the Python and independent Godot implementations. It is not a rules interpreter, deck-legality certification, or executable card catalog.

## Build and inspect

Store the three source files locally under data/raw (or pass their actual paths). Use the Scryfall Oracle Cards and Rulings bulk files (JSON array or newline-delimited JSON) and a Wizards Comprehensive Rules plain-text file. No runtime network or third-party Python package is required.

From the repository root, with the package installed:

```sh
python -m commander_simulator.knowledge build --cards data/raw/oracle-cards-20261202220203.jsonl --rulings data/raw/rulings-20261202220033.jsonl --rules "data/raw/Magic The Gathering Comprehensive R.txt" --database data/processed/mtg_knowledge.db
python -m commander_simulator.knowledge stats --database data/processed/mtg_knowledge.db
python -m commander_simulator.knowledge audit --deck examples/anikthea-canonical.txt --database data/processed/mtg_knowledge.db
python -m commander_simulator.knowledge card "Anikthea, Hand of Erebos" --database data/processed/mtg_knowledge.db
python -m commander_simulator.knowledge rule 614.5 --children --references --database data/processed/mtg_knowledge.db
python -m commander_simulator.knowledge glossary "Replacement Effect" --database data/processed/mtg_knowledge.db
python -m commander_simulator.knowledge search "token replacement copy" --limit 12 --database data/processed/mtg_knowledge.db
python -m commander_simulator.knowledge review "Anikthea, Hand of Erebos" "Doubling Season" "Parallel Lives" "Ondu Spiritdancer" --question "When the commander attacks and copies an enchantment with multiple token doublers, what triggers?" --rule 614.5 --rule 707.2 --rule 603.2c --rule 508.1a --database data/processed/mtg_knowledge.db
```

The build streams records, uses a temporary database in the output directory, validates it and atomically replaces the destination on success. Keep the source snapshots and regenerated database outside Git (data/ is ignored). Do not distribute upstream materials under the project's MIT code license. Download future snapshots from the original providers; record hashes rather than assuming filenames imply identical content. Close and reopen a repository after rebuilding its snapshot.

## Shared SQLite contract (schema 1)

Both engines may query the same generated database independently using a SQLite driver, without calling the other's simulation engine. PRAGMA user_version = 1. Open read-only and bind parameters; do not execute imported text as code. Optional FTS5 indexes are optimizations, not the authoritative records.

| Table | Key and purpose |
| --- | --- |
| metadata | key/value, including source_revision |
| data_versions | dataset, filename, sha256, effective_date (nullable), record_count |
| cards | oracle_id, canonical name, normalized_name, record_json (selected rules-relevant fields) |
| card_faces | oracle_id + face_index; face name, normalized_name, record_json |
| card_aliases | normalized_alias + oracle_id + kind; logical and face names |
| cards_without_oracle_id | retained records excluded from Oracle-ID lookups |
| rulings | id, oracle_id (nullable), source, published_at, comment, record_json |
| rules | rule_id, text, parent_id (nullable), kind |
| rule_references | source_rule_id + target_rule_id |
| glossary | term, normalized_term, definition |
| rules_fts / cards_fts | optional full-text search indexes |

Source revision hashes the source dataset checksums. Rule IDs are strings, including subrule suffixes; rules preserve order and body text. Parent/child relations cover chapters, sections, numbered rules and subrules. Cross-references link recognized explicit IDs; a range or implicit reference need not be exhaustively expanded. Rulings preserve source/date/comment and are linked by Oracle identity, not printing ID. Missing IDs, orphan rulings and ambiguous names are reported rather than guessed. Exact normalized full names have precedence for lookup. Face aliases can retrieve facts but are not a legal substitute for the full logical name in a deck audit. Oracle-only snapshots may not contain alternate flavor/printing names. Resolve these explicitly using authoritative print data, retain the original import, and check singleton by Oracle identity when implementing legality.

## Evidence review and coverage

Python KnowledgeRepository exposes exact card, rule, glossary, child and reference queries; bounded rule text search (FTS5 or deterministic lexical fallback); audit; and review. Review returns schema_version, status=review_required, source_revision, dataset versions, requested card records with rulings, unresolved names/ambiguous matches, proposed rules with retrieval_reasons, missing explicit IDs and limitations. Explicit requested rule IDs are prioritized, then curated subject hints, text matches and bounded parent/cross-reference context. These are retrieval candidates, not adjudications. Expand complete sections and inspect relevant card rulings to validate a conclusion; lexical results can miss pertinent rules.

The metadata_catalog adapter provides only exact known logical cards marked metadata_only. Existing strict engine preflight will reject unsupported cards and can emit combined evidence. It does not automatically construct behaviors. Later: persist reviewed interaction cases with versioned evidence, decisions, approved handlers and regression fixtures; human-reviewed results are promoted only after executable tests pass. In-run model calls, automatic rulings, verified-interaction persistence, and complete card/legality coverage are not implemented.

## Validated development snapshot

Scryfall export dates 2026-12-02, Comprehensive Rules effective 2026-11-06:
39,412 cards, 6,779 faces, 43,775 aliases, 80,941 rulings (zero orphan; two whitespace-only comments retained), 3,340 numbered rule records including headings, 1,356 linked cross-references, 744 glossary definitions. Source revision ea98ec5efbbdba2f54f858bff4c2de68ccad82cef5e5a6c7a14681fedeceebc8. SQLite integrity_check returned ok, foreign_key_check returned no rows; FTS5 enabled. Local database 146,644,992 bytes. The full import is reproducible from these user-provided source files, not required by CI.

Historical Anikthea export: 91/92 unique names found. Aerith's Curaga Magic is a flavor-name printing of Heroic Intervention (Wizards, https://magic.wizards.com/en/news/announcements/secret-lair-x-final-fantasy). The separate canonical-name example changes only that name, resolving 92/92 with 238 associated rulings across main, commander and candidates. This is metadata availability, not executable behavior coverage.

## Restoring the snapshot in a fresh session

See [HANDOFF.md](HANDOFF.md) for the active checkpoint and source verification checklist. The original conversation uploads were located again on 2026-12-03: oracle-cards-20261202220203.jsonl (211,784,383 bytes), rulings-20261202220033.jsonl (26,839,804 bytes), and Magic The Gathering Comprehensive R.txt (985,608 bytes). These are not tracked in Git and may need to be reattached or recovered from the earlier conversation. The filenames and build command above are unchanged. Confirm the actual source revision and comprehensive_rules SHA-256 (246474f2a742c142225cb82e72ce3e9987e6e5602a3817a859b0c2757f83d360) after rebuilding. Do not assume a database exists in a new runtime or use a newer online dump as an unreviewed substitute. Before certifying checkpoint S, independently recompute evidence_digest for Sungrass Prairie and Composer of Spring against the pinned records and run the full MTG_KNOWLEDGE_DB-enabled tests; a passing default CI alone cannot certify them.

December 3 recovery update: all three original Library records were located with the sizes above, but the session's file layer refused raw-byte materialization and no alternate original DB artifact was located. Reattach the three originals in a session with executable repository access. PR #5 remains draft. The branch's optional test explicitly checks the source revision, CR checksum and recomputes the two proposed digests; the 15 optional tests were skipped in CI. No raw files, replacement datasets or generated database were committed.
