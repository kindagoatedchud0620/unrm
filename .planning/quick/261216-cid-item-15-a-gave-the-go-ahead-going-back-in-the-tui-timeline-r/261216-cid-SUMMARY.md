---
phase: quick-261216-cid
plan: 01
subsystem: engine
tags: [replay, checkpoints, tui-timeline]
status: complete
commits: 1
plan_head_before: 0c609765734dc37fde9c12d1d39909fbf931f9b6
plan_head_after: c8dd8db
key-files:
  modified:
    - src/unrm/engine/core.py
    - tests/engine/test_redteam.py
actuals:
  tasks: 3
  commits: 1
---

# Phase quick-261216-cid Plan 01: Item 15 Summary

Going back in the TUI timeline now resumes `core._replay_to` from the nearest checkpoint (every max(64, events/16) events, started on the first step back), not from the first event.

Commit: c8dd8db `fix(core): going back in the timeline replays from a checkpoint (item 15)`. Not pushed.

Files touched: `src/unrm/engine/core.py` (19 lines added, 5 removed: `UNKNOWN` import, `_EVERY`, `_replay_to`; old `shortcut:` comment removed), `tests/engine/test_redteam.py` (`core` import, `test_going_back_replays_from_a_checkpoint`). No other engine file changed.

## Test evidence

- Red at HEAD (before the fix): `assert 119 <= (8 + 1)` in `test_going_back_replays_from_a_checkpoint`.
- Green after the fix: 9 selected replay/content tests passed, then the full suite: 626 passed.
- The test also asserts no step back yields "(content not available)", so every rebuilt version still passes content()'s sha256 check.

## Gates

`uv run pytest -q` (626 passed), `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy src` all pass.

## Deviations from Plan

None. Within the 30-line budget; the fallback path was not taken. `log.bases` is copied on save and on restore (T-261216-cid-01). Checkpoints start only on the first step back, so forward-only callers keep none (T-261216-cid-02).

## Known Stubs

None.
