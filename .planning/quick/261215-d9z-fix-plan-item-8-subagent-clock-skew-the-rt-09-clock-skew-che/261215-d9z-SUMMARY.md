---
phase: quick-261215-d9z
plan: 01
status: complete
subsystem: engine/replay
tags: [RT-29, RT-09, clock-skew, subagents]
key-files:
  modified:
    - src/unrm/engine/replay.py
    - tests/engine/test_redteam.py
commits: 1
plan_head_before: 7275800
plan_head_after: 1d8f3a679e3dbf9bd560172d2dc5c199fcd7b6be
actuals:
  tasks: 2
  commits: 1
---

# Quick 261215-d9z: Subagent clock skew (RT-29)

The RT-09 clock-skew check in `replay.run.apply` now identifies a writer by `ev.origin.transcript` instead of session id. `PathLog.bases` is typed `dict[str, set[Path]]`. Subagents share their parent's session id, so skew between two subagents, or between a subagent and the main thread, is now caught. The contradicting Write becomes UNKNOWN with the SKEW note, and best is the stale `old` fallback.

## Evidence
- RED before the fix: `-k skew_between_subagents` gave 3 failed (sub-sub, main-sub, sub-main) and 1 passed (session-session control).
- GREEN: all 4 pass. Guards pass: a subagent revert stays EXACT, and in-order subagents stay EXACT with best = from-B.
- `-k "skew or revert or in_order_stay_exact"` gives 8 passed. Full suite 418 passed. ruff check, ruff format --check and mypy are clean.
- Commit 1d8f3a6, touching only replay.py and test_redteam.py. Not pushed.

## Decision
Assumption delta: one session = one writer became one transcript file = one writer. api.py and records.py are unchanged.

## Deviations from Plan
None. Minor: the `bases` trailing comment moved above the field because ruff format wrapped the line.

## Known Stubs
None.

## Self-Check: PASSED
