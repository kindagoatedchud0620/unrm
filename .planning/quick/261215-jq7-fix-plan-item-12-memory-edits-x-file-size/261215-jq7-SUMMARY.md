---
phase: quick-261215-jq7
plan: 01
subsystem: engine
tags: [memory, replay, content, RT-32]
status: complete
commits: 1
plan_head_before: a0e4b82
plan_head_after: 4243daa
actuals:
  tasks: 3
  commits: 1
key-files:
  modified:
    - src/unrm/engine/replay.py
    - src/unrm/engine/core.py
    - tests/engine/test_redteam.py
    - docs/review/red-team.md
completed: 2026-12-15
---

# Phase quick-261215-jq7 Plan 01: Memory no longer grows with edits x file size

Drafts are sealed (size, sha256, known ranges) when replay records them and keep their text only if they are the path's newest confirmed E/P draft. api.content() re-materializes other versions with a forward cursor built on the shared `replay.advance`, guarded by a sha256 check.

Commit: 4243daa `fix(engine): memory no longer grows with edits x file size (fix-plan #12, RT-32)`.

## Measured (2 MB file x 300 Edits, originalFile null, tracemalloc)

| | HEAD a0e4b82 | after |
|---|---|---|
| api.scan peak | 1,253,293,757 B (test) / 1,254 MB (plan) | 38,038,452 B (38 MB) |
| content() of v150, v0, v300 peak | 636 MB (plan) | 15,892,660 B (16 MB) |
| held after | - | 5,492,689 B |

Matches the planner's prototype (38 / 16 MB). Full suite: 472 passed in 23.05 s (468 + 4 new). ruff check, ruff format --check and mypy src are clean.

## Deviations from Plan

- Tests for Tasks 1 and 2 were written together before any code (one RED run at HEAD: big-file peak, skew index 3, and tampered-backup failed; timeline test passed at 31 steps). Implementation and the sha256 guard were then added in one pass; the plan's intermediate "Task 1 green, Task 2 red" state was not run separately. Single atomic commit as required.
- Otherwise none: plan executed as written. Signatures of `sc.scan_file` / records.py untouched (jq8-safe).

## Known Stubs

None.

## Self-Check: PASSED

- Files exist: replay.py, core.py, test_redteam.py, red-team.md (all in commit 4243daa).
- Dead-code gate 0, new-function gate 3, RT-32 ticked, no uncommitted changes in src/tests/docs.
