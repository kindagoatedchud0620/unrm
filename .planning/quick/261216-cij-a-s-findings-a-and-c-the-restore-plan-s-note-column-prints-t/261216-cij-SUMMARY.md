---
phase: quick-261216-cij
plan: 01
status: complete
commit: 9014579
files: [src/unrm/cli/commands.py, tests/cli/test_commands.py, docs/review/fix-plan.md]
---

# Quick 261216-cij: restore plan cuts stale commands unless -v; usage says PATH...

Restore plan notes (stale and --at) now use cmd_view's 60-char cut unless -v; --json reasons keep the whole command. `restore --help` shows `[OPTIONS] PATH...`. A bare `unrm restore` is still a usage error (exit 2, JSON code 2).

## Red before green
- test_restore_plan_shortens_stale_command_unless_verbose: failed, the whole sed command was in the plain dry-run output (no cut).
- test_restore_usage_says_path: failed on `[OPTIONS] PATH...` in help (Typer printed `{paths}...`).

## Deviations
- [Rule 3] Typer 0.29 vendors click privately (typer._click), so a MissingParameter override was not possible with public API. Instead `paths` is an optional argument (default None) and restore_cmd fails with `_fail(USAGE, ...)` when empty; `_RestoreCommand.collect_usage_pieces` rewrites `[PATH]...` to `PATH...`. Behaviour of a bare restore is the user's decision: exit 2, nothing written, JSON `{"error", "code": 2}`.
- The addendum's message mentioned `--glob`, which restore does not have (globs go in PATH). Message is "restore needs a PATH (a file, folder or glob), e.g. unrm restore src/app.py".
- The bare-restore error is now the plain `unrm: ...` line, not Click's usage box.

## Gates
pytest 643 passed; ruff check, ruff format --check, mypy src all clean.
