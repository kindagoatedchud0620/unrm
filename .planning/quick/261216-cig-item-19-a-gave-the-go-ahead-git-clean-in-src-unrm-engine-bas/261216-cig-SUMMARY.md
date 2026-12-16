---
phase: quick-261216-cig
plan: 01
status: complete
commits: 2
plan_head_before: af2ccb5b55e00d35c44c9a77aade8ac5373abd8b
plan_head_after: 6833189b904e1d8406273e848fa080c801c21654
actuals:
  tasks: 3
  commits: 2
---

# Quick 261216-cig: git clean long-option abbreviations (item 19)

`_git_clean` in src/unrm/engine/bash.py now understands git's unique-prefix rule for long options, so harmless runs stop tainting and real cleans keep tainting.

## Commits

1. dba3964 `fix(bash): git clean --dry/--inter abbreviations are dry or interactive runs (item 19)` (Tasks 1-2)
   - Any word starting with `--` that is a prefix of `--dry-run` or `--interactive` returns None (no ops).
   - Files: src/unrm/engine/bash.py, tests/engine/test_bash.py (test_git_clean_abbreviations), tests/engine/test_redteam.py (3 rows), docs/review/fix-plan.md (one Follow-ups line).
   - Red before fix: test_git_clean_abbreviations and the `--dry -fdx` and `--inter -fd` do_not_taint rows failed (3 failed, 25 passed); green after: 28 passed. Full suite 633 passed.
2. 6833189 `fix(bash): git clean --exclude abbreviations and last-flag-wins dry run (item 19 follow-up)` (Task 3)
   - Long words resolve against the full git clean option list (with `--no-` forms) by unique prefix. Ambiguous or unknown words match nothing, so they count as a real clean.
   - `--excl build` (any `--e...` prefix, with or without `=`) consumes its value; `-n`/`-i` followed by `--no-dry-run`/`--no-interactive` (or an abbreviation) turns the dry run off. Dry-run and interactive are tracked separately.
   - `--dry-run=x` and friends (a git error) keep tainting, as at HEAD.
   - The two Follow-ups lines were removed.
   - Red before fix: test_git_clean_abbreviations plus the `--excl build` and `-n -fd --no-dry-run` redteam rows failed (3 failed); green after. Full suite 635 passed.

## Deviations

- [Rule 1 - Bug, caught by tests before commit] First draft of commit 2 treated the short `-d` flag as a dry run (a key collision with the `d` of `--dry-run`); the existing `git clean -fd` rows failed immediately, and the keys were renamed to `n`/`i`. Never committed.
- [Rule 1 - safety] Added an `=` guard so `--dry-run=x` does not become a dry run (would have been a new under-taint vs HEAD); test row added.
- Task 2's Follow-ups line was added in commit 1 and dropped in commit 2, as the plan and addendum specify.

## Gates (both commits, run separately)

pytest -q (633 then 635 passed), ruff check, ruff format --check, mypy src: all passed.

## Known Stubs

None.

## Self-Check: PASSED

Both commits exist on fix/bugs-8-22; nothing pushed; .planning/ and COORD.md not committed.
