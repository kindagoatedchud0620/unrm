---
phase: quick-261215-vtv
plan: 01
subsystem: cli
tags: [paths, glob, restore, symlinks, canon]
status: complete
requires: []
provides:
  - "user path args and --project matched via engine canon, realpath and $PWD"
  - "--glob any-depth names, **/ zero-or-more folders, component-aligned folder suffixes"
affects: [src/unrm/cli/commands.py, src/unrm/cli/safety.py]
key-files:
  created: [tests/cli/test_finding.py]
  modified: [src/unrm/cli/commands.py, src/unrm/cli/safety.py, tests/cli/test_commands.py]
decisions:
  - "--project is matched in the CLI (_in_project), not in api.Filter; engine unchanged"
commits: 1
plan_head_before: 995e459
plan_head_after: 4cf416e
actuals:
  tasks: 3
  commits: 1
---

# Phase quick-261215-vtv Plan 01: Fix-plan items 15 and 16 (finding files) Summary

User path arguments and `--project` now go through engine `paths.canon` plus realpath and `$PWD` (when it is the cwd), and `--glob` names, `**/` and folder suffixes match on whole components.

## What changed
- `safety.py`: `user_paths`, `_same_dir`; `_in_place_target` also tries canon/logical forms of `--project` that are the same folder; `plan_restore` passes `project or root`.
- `commands.py`: `_keys` (canon), `_within`, `_matcher`, `_glob`, `_suffix_root`, `_glob_matcher`, `_in_project`; `_lookup` returns `(records, ambiguous)`; new `_no_match` hint and `--glob` help; `list` no longer passes project to `api.Filter`.
- Tests: new `tests/cli/test_finding.py` (43 tests); two in-place tests in `test_commands.py` use canonical keys.

## Verification
- RED shown at HEAD: Task 1 tests 12 failed; Task 2 tests 21 failed / 22 passed. GREEN: tests/cli 191 passed.
- `uv run pytest -q` 515 passed; `ruff check .` clean; `mypy src` clean; `ruff format --check src tests` and `--exclude .planning .` clean.
- Source grep gates match the plan's EXPECT values; engine untouched.

## Deviations from Plan
None to the code. One gate note: plain `uv run ruff format --check .` exits 1 only because ruff also formats the python fence inside the untracked PLAN.md (`.planning/.../261215-vtv-PLAN.md`, the plan-only "Task 2 adds" marker comments). It is not a committed file; the committed tree passes the same check with `--exclude .planning`.

## Not done
- Optional CLI spot-check (Task 3 step 2) skipped; covered by the symlink-fixture tests.
- Commit was made on `main` as instructed (sequential inline mode); not pushed.

## Known Stubs
None.

## Self-Check: PASSED
Commit 4cf416e exists, touches exactly the 4 plan files, ends with the Co-Authored-By trailer.
