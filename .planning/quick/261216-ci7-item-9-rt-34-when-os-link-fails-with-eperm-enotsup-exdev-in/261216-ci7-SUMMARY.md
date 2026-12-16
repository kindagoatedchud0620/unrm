---
phase: quick-261216-ci7
plan: 01
status: complete
commits: 1
plan_head_before: c135734
plan_head_after: 372f36e
actuals:
  tasks: 2
  commits: 1
---

# Quick 261216-ci7 (item 9 / RT-34): Summary

`unrm restore --in-place --force` now says why it refused when the backup hard link fails with EPERM, ENOTSUP or EXDEV, and tells the user to restore with `--to` on another disk.

Commit: 372f36e `fix(safety): --force without hard links says why and to use --to (RT-34)`

## What changed
- `src/unrm/cli/safety.py`: in `_overwrite`, the backup `os.link` is wrapped in try/except OSError. Only EPERM, ENOTSUP and EXDEV become a single-argument `OSError` with the new message. Every other errno, including EEXIST, is re-raised unchanged, so a backup is never silently replaced.
- `tests/cli/test_safety.py`: `test_overwrite_without_hardlinks_says_why`, parametrized over the three errnos. It checks the error text, that the file keeps its bytes, and that the folder listing is exactly `["f.sh"]`.
- `docs/review/red-team.md`: RT-34 ticked with a fixed-note sub-bullet.

## Red then green
- Before the fix: 3 failed, 84 deselected, all on the error-text assertion (for example `OSError: Cross-device link`).
- After the fix: `tests/cli/test_safety.py` 87 passed.

## Gates
- `uv run pytest -q`: 611 passed
- `uv run ruff check .`: all checks passed
- `uv run ruff format --check .`: 67 files already formatted
- `uv run mypy src`: no issues found in 17 source files

## Deviations from Plan
None. The plan was executed as written.

## Left as is
An overwrite that fails after the backup link was made still leaves its `.unrm-bak-*`. That file is a second name for the untouched original, so no data is at risk. The plan chose a message change only, so there is no copied-backup fallback. The `.unrm-tmp-*` debris was already fixed by RT-27 (70ab5b4).

## Known Stubs
None.

## Self-Check: PASSED
Commit 372f36e exists on fix/bugs-8-22 and touches only the three plan files. Nothing was pushed.
