# Prompt for a new development session

Copy the text below into a fresh conversation in the Goldfish Simulator project. No separate handoff attachment is needed if the GitHub connector can read this repository.

---

Continue development of Commander Simulator at https://github.com/DonathanDev/Commander_Simulator.

Read these files on main first, then read the current active branch/PR versions (main can lag an unmerged checkpoint): docs/HANDOFF.md, docs/DEVELOPMENT_WORKFLOW.md, docs/GDD.md, docs/DEVELOPMENT.md, docs/KNOWLEDGE.md and README.md. The handoff is the fast recovery guide, the GDD is our authoritative product specification, and actual GitHub source/tests/evidence are the implementation source of truth. Do not restart or merely summarize.

As of December 3, 2026, M1 checkpoint S is open as draft PR #5 (https://github.com/DonathanDev/Commander_Simulator/pull/5) on m1-paid-mana-foundation. Gameplay main remains R (PR #3); documentation PR #4 is merged. Audited S code head e4e77cecb7a4afd262a71a6f451f85df6db414ed, followed by updated branch docs. Recheck live refs and CI. Both PR jobs passed 392 tests with 15 actual-data tests skipped. The code audit, paid-mana improvements, Composer regressions and replay v16 are committed. The remaining merge gate is recovering original source files, rebuilding the SQLite snapshot, verifying the exact pinned source revision/CR hash/card evidence digests, executing the full suite and actual-data smoke trials. The three original files were found in Library by exact name/size, but raw-byte materialization failed. Reattach them if needed; do not substitute newer data or merge only on synthetic CI. Read branch HANDOFF.md for precise state and commands.

Work continuously through implementation, tests, debugging, evidence verification, documentation and meaningful merges. Use subagents when available. You have authorization for routine engineering choices, commits, branches, pull requests, CI and merging validated checkpoints. Notify me of every PR with link, scope, validation and merge status. Do not stop at intermediate commits or progress updates. Ask questions for significant design decisions or genuine blockers; report actual tool limits rather than inventing work. Keep unsupported mechanics strictly gated and never fabricate test results, fingerprints, coverage or benchmarks.

Our next deliverable is a coherent validated S merge, then Calix and remaining mechanics or M2 groundwork as appropriate. Both this Python build and the future independent Godot-Kindling build follow the same GDD and acceptance criteria.

Begin actual development now, continuing through the next meaningful stopping point.

---
