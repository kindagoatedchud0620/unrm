---
phase: quick-261215-vtx
plan: 01
subsystem: cli
tags: [cli, output, fix-plan-18, fix-plan-19, fix-plan-20]
status: complete
commits: 1
plan_head_before: ff9e263
plan_head_after: fe0f230
key-files:
  modified:
    - src/unrm/cli/text.py
    - src/unrm/cli/commands.py
    - tests/cli/test_commands.py
actuals:
  tasks: 3
  commits: 1
---

# Phase quick-261215-vtx Plan 01: list/missing/show output Summary

Removing commands are cut to 60 visible characters in `missing` and `show` (full with `-v` and in `--json`), `--restorable` hides best-less rows with a counted stderr line, and `show` prints `moved to <dest>`.

## What changed

- text.py: `CMD_WIDTH = 60`, `cmd_view(cmd, full=True)` (cleans first, then cuts, so no raw control byte can come back), `what(v, full=True)`, `stale_note(rec, full=True)`. Defaults keep the TUI, restore and `_at_notes` unchanged.
- commands.py: `RestorableOpt` on `list_cmd` and `missing_cmd` (so `deleted` too); `_list` counts best-None records, then filters; `_print_files` prints `N not rebuildable (--restorable hides them)` or `(hidden by --restorable)` on its own stderr line (none when N is 0); `_removed_text(rec, full, dest=True)`; `show_cmd` uses `full = c.verbose > 0`, prints `moved to` after the removed line (without the duplicate `→ dest`), and shortens the stale line and timeline notes; `-v` help now says "Show full commands and skip/unknown counts (repeatable)."
- vtw's `disk_label` use in `_print_files` and `show_cmd` is kept.
- Tests: `test_cmd_view_cuts_after_cleaning`, `test_long_command_shortened_unless_verbose`, `test_restorable_filter_and_count`, `test_show_says_where_a_moved_file_went`. All four failed at HEAD (ImportError, full command printed, count line missing / no such option, no `moved to` line), pass now.

## Verification

- `uv run pytest -q`: 524 passed (4 new).
- `uv run ruff check .`, `uv run ruff format --check src tests`, `uv run mypy src`: clean.
- Commit fe0f230 holds exactly the three files; TUI and engine untouched.

## Deviations from Plan

None. The plan's `ruff format --check .` was run as `ruff format --check src tests` per the batch constraints.

## Known Stubs

None.

## Threat Flags

None. Command and moved_to text still pass through `_e()`; the cut happens after cleaning.

## Self-Check: PASSED
