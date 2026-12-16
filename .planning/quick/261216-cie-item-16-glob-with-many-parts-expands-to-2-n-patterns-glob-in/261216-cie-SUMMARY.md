---
phase: quick-261216-cie
plan: 01
status: complete
commits: 1
plan_head_before: c8dd8db
plan_head_after: af2ccb5b55e00d35c44c9a77aade8ac5373abd8b
key-files:
  modified:
    - src/unrm/cli/commands.py
    - tests/cli/test_finding.py
    - docs/review/fix-plan.md
actuals:
  tasks: 2
  commits: 1
---

# Quick 261216-cie: glob with many `**/` parts (item 16)

`_glob` now collapses consecutive `**/` into one and refuses more than `_MAX_GLOBSTARS = 6` separate `**/` parts with `typer.BadParameter` (exit 2, JSON under --json), bounding work to 64 fnmatchcase calls per path.

## Red then green
- Red: `test_glob_globstar_cap` failed at HEAD (exit 1, not 2). Both `test_glob_many_globstars_fast` rows failed the under-1 s assertion (about 10 s each at HEAD, so the 20 s alarm did not fire; they failed on the timing assert, not on a kill).
- Green: test_finding.py 53 passed, including every test_glob_rules row.

## Gates
pytest 629 passed; ruff check clean; ruff format --check clean; mypy clean.

## Notes
- The cap error raises lazily, on the first path checked. With an empty index nothing is checked, so the command just ends with nothing matched.
- No call-site checks were added; the fix lives once in `_glob`.

## Deviations from Plan
None.

## Self-Check: PASSED
Commit af2ccb5 exists on fix/bugs-8-22 and touches exactly the three planned files.
