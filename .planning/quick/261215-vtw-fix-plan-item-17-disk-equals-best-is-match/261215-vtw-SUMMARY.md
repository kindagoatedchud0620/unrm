---
phase: quick-261215-vtw
plan: 01
subsystem: engine, cli, tui
tags: [disk-status, verify, fix-plan-17, FT#2]
status: complete
commits: 1
plan_head_before: 4cf416e
plan_head_after: ff9e26381a1f44dbfd5c0bbd7eb5c596a834cae7
actuals:
  tasks: 2
  commits: 1
key-files:
  modified:
    - src/unrm/engine/core.py
    - src/unrm/engine/api.py
    - src/unrm/cli/text.py
    - src/unrm/cli/commands.py
    - src/unrm/tui/app.py
    - tests/engine/test_readonly_and_reports.py
    - tests/cli/test_commands.py
    - tests/tui/test_app.py
---

# Phase quick-261215-vtw Plan 01: disk equal to best is match Summary

`list` and `verify` now agree: a file whose disk bytes equal the EXACT best is `match` even when unknown, removed or partial events came after it. list/show/TUI label it `match (stale)` when stale_by is set.

Commit: ff9e263 `fix(engine): disk equal to best is match, even when stale (fix-plan 17, FT#2)`.

## Definition of match

- `match` = regular, readable file on disk (<= 50 MB DISK_CAP), `best` is EXACT, disk bytes equal best's bytes. Later events (unknown writes, logged removals, partial reads) don't change this.
- The rule is disk == best (the newest confirmed version, when exact, is best).
- `changed` = on disk but not `match`. `missing` unchanged.
- Display: `match (stale)` only on `match` with stale_by. JSON keeps `disk: "match"` plus `stale`.
- verify: `exact` unchanged; `stale_match` = newest confirmed version not exact but disk MATCH. Invariant: list match count == exact + stale_match.
- Accepted: a removed-in-logs file that is back with best's bytes shows `match` while show still says "removed by ...". The TUI "changed" filter no longer lists stale-but-equal files.

## RED / GREEN

- RED at HEAD 4cf416e: all 5 new tests failed (2 engine params and the CLI JSON test at disk == "match"; the CLI label test and the TUI test at "match (stale)").
- GREEN: all 5 pass. Full suite 520 passed. ruff check, ruff format --check src tests, mypy src all clean.
- `_disk(path, best)` in core.py; verify's UNKNOWN-only disk re-read replaced by `stale_match += rec.disk is DiskStatus.MATCH`. api.py comment-only edits. New `disk_label` in cli/text.py used by commands.py (list/missing rows, show header) and tui/app.py (file table; filter and sort still use the enum; one help line added).
- safety.py untouched; no restore code reads FileRecord.disk.

## Deviations from Plan

None. The plan's pytest count (477) differs from the actual (520) because vtv and other items added tests.

## Docs that become wrong (not edited here; for Phase 5)

- docs/design.md §2.7 "Disk status" (~line 104): "MATCH if the bytes equal best.content and the last version is EXACT". The "and the last version is EXACT" part is now false.
- docs/review/fix-plan.md real-log notes "match 405" (~line 31) and "410 match" (~line 44): the `list` match count on real logs will rise by roughly the FT#2 stale-but-equal count (~300). verify's checked/exact are unchanged.
- docs/review/field-test.md FT#2 row: now fixed.
- README.md: verify numbers (575 checked, 99.5%) unaffected, because checked/exact don't change. The label table (~line 106) has no `match (stale)` row; Phase 5 may add one.

## Known Stubs

None.

## Self-Check: PASSED

Commit ff9e263 exists; the 8 files are committed; working tree clean for src/tests.
