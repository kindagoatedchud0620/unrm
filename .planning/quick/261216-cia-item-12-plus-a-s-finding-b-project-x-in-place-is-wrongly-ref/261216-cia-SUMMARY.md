---
phase: quick
plan: 261216-cia
status: complete
commits: 1
plan_head_before: c41705f
plan_head_after: cced382
---

# Quick 261216-cia: restore expands ~ in --project/--to (item 12 + A finding b)

`restore_cmd` now calls `expanduser()` on `--project` and `--to` once at the CLI boundary (safety.py untouched, so log paths are never tilde-expanded), and `--in-place` without `--project` is a plain `_fail(USAGE, ...)` message instead of Click's Invalid value box.

Commit: cced382. Files: src/unrm/cli/commands.py, tests/cli/test_commands.py.

## Red (before the fix)
- `test_restore_expands_tilde_in_project_and_to`: exit 3, reason "path is outside --project or not safe to write".
- `test_in_place_without_project_says_how`: exit 2 but stderr is Click's boxed error ("... requires --project"), not the new message.

## Green (after)
pytest 619 passed; ruff check clean; ruff format --check clean (67 files); mypy src clean (17 files).

## Deviations
None.

## Self-Check: PASSED
