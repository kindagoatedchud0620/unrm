---
phase: quick-261215-da2
plan: 01
subsystem: engine/bash
tags: [git-clean, taint, fix-plan-11]
status: complete
key-files:
  modified:
    - src/unrm/engine/bash.py
    - tests/engine/test_redteam.py
    - tests/engine/test_bash.py
metrics:
  completed: 2026-12-15
actuals:
  tasks: 3
  commits: 1
plan_head_before: 8b0b8e1
plan_head_after: 5f78a8a83a70b259464acfed5ae96e4ce1f262fc
---

# Quick 261215-da2: bare `git clean` taints the cwd tree

Bare `git clean -fd`/`-fdx`/`-ffdx`/`-xdf` and `git -C sub clean -fd` now emit the repo-wide `("tree", cwd, "clean")` op, so files under the cwd get an UNKNOWN version with `stale_by.command` set. `-n`/`--dry-run`/`-i`/`--interactive` produce no ops. `-e`/`--exclude`/`--pathspec-from-file` values are never read as targets. Path operands taint only those trees via `_catch_all`.

## Changes
- `bash.py`: new `_git_clean(args)` helper; `clean` rule in `_git_repo_wide`; `elif sub == "clean"` branch in `parse()`'s git block. The `outer` return from item 7 is untouched, so `git -C` does not leak.
- `test_redteam.py`: six git clean rows in RT-02 plus a `stale_by.command` assertion for all rows; three dry-run/interactive rows in RT-03.
- `test_bash.py`: `test_git_clean_flags` parser matrix.

## Deviations from Plan
Tasks 1 and 2 were implemented in one pass: `_git_clean` was written in its final form (with `-e` value handling) instead of the interim plain character check. The RED step for the redteam rows was run first (6 failed, as predicted). Not modelled as `rm`. No other deviations.

## Verification
pytest 450 passed, ruff check and format clean, mypy clean. One commit, 3 files, not pushed.

## Self-Check: PASSED
