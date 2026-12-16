---
phase: quick-261216-cic
plan: 01
status: complete
commits: 1
plan_head_before: b51b893
plan_head_after: 0c60976
actuals:
  tasks: 2
  commits: 1
---

# Quick 261216-cic: q cancels the scan during per-file record building (item 14, RT-36 follow-up)

core.scan now calls `progress(len(found), len(found))` once per file before `_record(log)`, so the TUI's raise-to-cancel stops the scan between files.

## Commit

0c60976 fix(core): q also cancels the scan while file records are built (item 14, RT-36 follow-up). Not pushed.

Files: src/unrm/engine/core.py (+2), src/unrm/engine/api.py (Progress comment only), tests/tui/test_app.py, tests/engine/test_readonly_and_reports.py.

## Red / green

- Red (tests edited, src untouched): 2 failed, 1 passed. test_quit_cancels_scan[per-file] failed at the stop assertion, test_stats_and_filters failed with `1 == 1 + 2`. The in-transcript case passed.
- Green: 3 passed in 3 of 3 runs (about 1.1-1.6 s total).

## Gates

pytest 625 passed; ruff check clean; ruff format --check clean (67 files); mypy src clean.

## Deviations

- Rule 3: the first version of the new assert comment in test_readonly_and_reports.py exceeded 100 columns (E501). It was shortened.
- The branch moved since planning, so edit points were found by text. Test totals differ from the plan (625 vs 592).

## Self-Check: PASSED
