---
phase: quick-261215-d9x
plan: 01
subsystem: engine
tags: [bash-parser, replay, mv-cp, no-clobber]
status: complete
commits: 1
plan_head_before: 6db26af
plan_head_after: 5c56162
actuals:
  tasks: 2
  commits: 1
key-files:
  modified:
    - src/unrm/engine/bash.py
    - src/unrm/engine/replay.py
    - tests/engine/test_redteam.py
    - tests/engine/test_bash.py
    - tests/engine/test_replay.py
---

# Quick 261215-d9x: cp/mv no-clobber flags (fix-plan #6, SE#1) Summary

`_mv_cp` now records a `keep` flag (-n/-i/-u/-l clusters, --no-clobber/--interactive/--link/--update[=...]). Replay gives a tracked non-absent or never-seen target an UNKNOWN version (note KEPT) instead of the source's bytes; known-absent targets still get the copy, plain cp/mv unchanged.

- RED: 16 failed, 5 passed (as planned). GREEN: 21 clobber tests pass; full suite 406 passed; ruff check/format and mypy clean.
- Commit 5c56162 (five plan files only). Not pushed. No records.py/core.py change.

## Deviations from Plan

None - plan executed exactly as written.

## Known Stubs

None.

## Self-Check: PASSED
