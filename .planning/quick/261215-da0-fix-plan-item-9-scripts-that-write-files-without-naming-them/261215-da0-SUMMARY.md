---
phase: quick-261215-da0
plan: 01
subsystem: engine/bash
tags: [fix-plan-9, bash-parser, stale-labels]
status: complete
commits: 1
plan_head_before: 1d8f3a6
plan_head_after: 10aa68f
key-files:
  modified:
    - src/unrm/engine/bash.py
    - tests/engine/test_redteam.py
    - tests/engine/test_bash.py
    - docs/review/red-team.md
actuals:
  tasks: 3
  commits: 1
---

# Quick 261215-da0: scripts run by file name soft-taint the cwd tree

A script run by file name (interpreter + script file, `python -m <unknown module>`, or a program run by path) now emits a soft `untrackedtree` for its cwd, so tracked files under it show stale instead of exact. Commit 10aa68f.

## Changes
- `bash.py`: new `_PY_MODULES`; `_unwrap` unwraps `python -m X` only for X in it; `_tree_writer` returns True for an interpreter with a script or `-m`, and for a program run by path (after the named-tool branches); `_catch_all` shortcut note rewritten.
- `test_redteam.py`: `test_script_runs_soft_taint_cwd_tree` (14 rows) and `test_script_taint_is_soft`.
- `test_bash.py`: `test_interpreter_script_operand_not_tainted` replaced (deliberate update) by `test_script_runs_taint_cwd_tree`; 4 more read-only rows.
- `red-team.md`: Phase 4 exit leftover marked closed.

## RED evidence
Before the bash.py change: 10 failed, 6 passed (the 9 plan should-taint rows plus an extra `(python fix.py)` subshell row I tried). After dropping the subshell row: 9 should-taint rows fail at HEAD by the same logic, all 15 pass after.

## Deviations
- Subshell check (batch instruction): `(python fix.py)` does NOT taint after item 7. A paren-cut segment (`ok=False`) takes the `if not ok:` branch in `_command`, which only calls `_catch_all` and never `_tree_writer`. The plan puts that branch out of scope, so I did not edit it and did not add a test row. It counts one unparsed segment and gives no op, so files stay exact. Same for `(cd sub; python fix.py)`. Follow-up for the item-7 owner.
- Inline `python -c` / heredoc behaviour checked and unchanged.

## Gates
`uv run pytest -q` 433 passed; `ruff check`, `ruff format --check`, `mypy src` clean.

## Known limits
Script writes outside the cwd, `source x.sh`, and scripts inside `( ... )` are not tainted (see shortcut note).

## Self-Check: PASSED
