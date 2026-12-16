---
phase: quick-261215-vty
plan: 01
subsystem: cli
tags: [json-errors, version, restore-messages, help-text]
requirements: [SE#9, FT#8, FT#12, FT#13, RT-38]
key-files:
  modified:
    - src/unrm/cli/commands.py
    - src/unrm/cli/safety.py
    - tests/cli/test_commands.py
    - tests/cli/test_safety.py
    - docs/review/red-team.md
metrics:
  completed: 2026-12-15
status: complete
actuals:
  tasks: 3
  commits: 1
plan_head_before: fe0f2303fee5ab7f2664c5ea73f432e932b37120
plan_head_after: f0ca095
---

# Phase quick-261215-vty Plan 01: JSON errors, --version, restore messages Summary

With `--json`, every covered error is one `{"error", "code"[, "details"]}` object on stdout via `_fail` and `_JsonErrors.invoke`. `unrm --version` is added, RT-38 plan messages name the blocking file and say `nothing written (...)`, and the help epilogs reflow.

## What changed

- `_fail(c, code, msg, details)` is the single fatal-error exit. `_scan`, `_find_one`, `_restore_select`, `restore_cmd` (--force without a terminal, existing output folders) and ambiguous matches all go through it. `_no_match` now returns its message instead of printing it.
- `_get(ctx, as_json)` makes the command's own `--json` count for error routing.
- `_JsonErrors(TyperGroup).invoke` turns Click usage errors raised after the root callback into JSON when JSON output is on.
- `--version` is an eager root option reading `importlib.metadata`. The err Console is no longer folded at 80 columns when piped.
- EPILOG and RESTORE_EPILOG use backslash continuations, so Rich reflows each paragraph.
- `_print_plan` prints `nothing written (<shared reason>)` when nothing is written.
- `safety._in_the_way` and `plan_restore` report the blocking file and the would-be target for a regular file in the way (restore-folder mode only).
- RT-38 is ticked in docs/review/red-team.md.

## Gates

`uv run pytest -q` (555 passed), `uv run ruff check .`, `uv run ruff format --check src tests` and `uv run mypy src` all clean. All 31 new tests failed at HEAD (31 failed, 197 passed in tests/cli) and pass now.

## Deviations from Plan

**1. [Rule 3 - Blocking] test_restore_exists_only_says_nothing_written fixture key**
- **Issue:** since vtv, `--project` matching compares canonical keys. On macOS tmp_path is under `/private/var`, which the engine canonicalizes to `/var`. The test's fake record used the raw `/private/var/...` key, so nothing matched under `--project`.
- **Fix:** the test builds the key with `paths.canon(...)`, as other tests in the file already do. This is a one-line change to the plan's test, not a source change.
- **Files:** tests/cli/test_commands.py

No `_JSON_ERRORS` row needed adjusting. Other work followed the plan, including the departure that adds no help-width setting.

## Known Stubs

None.

## Threat Flags

None.

## Issues

While reading a truncated tool output, one Read touched a harness-persisted tool-result file under `~/.claude/projects/.../tool-results/`. It was read-only, one line only, and not a transcript. Nothing under `~/.claude` was written.

## Self-Check: PASSED

Commit f0ca095 touches exactly the 5 planned files and ends with the Co-Authored-By line. Nothing was pushed.
