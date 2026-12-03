# Development workflow — owner-approved operating agreement

Effective 2026-12-03. Applies to the ongoing Python Commander Simulator project. The shared GDD remains authoritative for product scope and acceptance. See [HANDOFF.md](HANDOFF.md) for the current recovery state.

## Execution
- Continue through coherent batches of implementation, testing, debugging, documentation, CI and merging. Individual commits, passing tests, completed cards and progress updates are not stopping points.
- Use subagents when available and beneficial for independent mechanics, evidence review, testing, performance and code review. Never claim unavailable agents were used. Parallelize safe independent tasks; serialize conflicting writes.
- The owner authorizes routine engineering choices, branch creation, commits, PR creation, CI verification and merges of validated checkpoints. Consult the owner for consequential architecture, scope, data-version/distribution decisions or required inputs.
- Resolve recoverable failures autonomously; continue useful independent work around blockers. Stop at completed milestones/merge points, significant decisions, genuine blockers or actual execution limits. Do not promise background work.
- Give concise factual progress updates during work, not as substitutes for execution.

## Git and quality gates
1. Verify live main/active refs, ancestry and working tree; branch from current stable main or incorporate main into unfinished branch without rewriting its history.
2. Read GDD and relevant source/tests; implement reusable rules primitives, then reviewed handlers.
3. Validate unit and engine integration, actual pinned evidence and fingerprints, deterministic replay, seeded smoke runs and performance as applicable. Default CI skips optional actual-data tests; distinguish executed, skipped, failed and unverified tests.
4. Fix failures and update README, DEVELOPMENT and HANDOFF with measured results and limitations. Increment replay/pilot versions when necessary. Change GDD version only for actual specification changes.
5. Open PR to main, notify owner with PR number/link/scope, check Python 3.12 and 3.13 PR CI, merge validated checkpoints using regular merge commits (expected head SHA when supported); verify new main. Do not merge unvalidated gameplay merely to maintain momentum.
6. Keep historical branches and meaningful commits. Do not force-push, delete history or commit raw datasets/generated database/secrets as a routine shortcut.

## Reporting
Every PR must be reported even if autonomously merged: number, link, purpose, validation evidence and merge status. Clearly separate authored handlers from actual-card-certified coverage, physical slots from unique names, synthetic fixtures from real-deck trials, diagnostics from gameplay outcomes, and inert-opponent queries from adversarial simulation. Never manufacture fingerprints, tests, benchmark figures, coverage or win rates. State tool/resource limitations and material choices made without explicit guidance.

## Session transitions
Update HANDOFF.md with current stable main, active branch/head, PR/CI status, known issues, exact next action, data recovery and validation commands. Keep NEW_SESSION.md concise and reusable. New chats should read these files and GDD rather than reconstructing the entire conversation. Preserve the independent Godot-Kindling comparison using common GDD fixtures and rubric.
