---
phase: quick-261216-ci8
plan: 01
status: complete
commits: 1
commit: ca60e21
files: [src/unrm/cli/commands.py, tests/cli/test_finding.py, docs/review/red-team.md]
---

# Quick 261216-ci8: RT-15 warn when case/NFC folding merges log keys

`unrm doctor` (text and --json) now warns with a count when `paths.group_key` merged log keys that differ only by case or Unicode form. The restore plan adds a "merged from N log spellings" note to each merged file. No engine change.

## Red run
Before the source edit, `pytest -k case_merged_keys_warned` gave `1 failed, 1 passed`. fold=True failed at `assert len(warned) == fold` (0 == True). fold=False passed.

## Changes
- commands.py: `_spellings(rec)` counts distinct `e.path` over `rec._unrm_evs`. It returns 1 for Windows keys. doctor and restore_cmd use it.
- test_finding.py: `test_case_merged_keys_warned`, parametrized on fold True/False.
- red-team.md: RT-15 ticked, with a "warned" sub-bullet.

## Gates
pytest 613 passed; ruff check clean; ruff format --check clean; mypy src clean. `git diff --name-only -- src/unrm/engine` is empty.

## Deviations
One ruff format pass on the new test signature. Otherwise none.

## Self-Check: PASSED
Commit ca60e21 lists exactly the three files. Nothing pushed.
