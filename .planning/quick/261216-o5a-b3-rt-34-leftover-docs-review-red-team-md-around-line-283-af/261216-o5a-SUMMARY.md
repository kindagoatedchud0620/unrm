---
phase: quick-261216-o5a
plan: 01
status: complete
commits: 1
plan_head_after: 7f6c7ae
---

# 261216-o5a: RT-34 leftover, failed overwrite drops its backup link

A failed overwrite (ENOSPC before the replace) now removes its just-made `.unrm-bak-*` only while it is a second name for the untouched original. The unlink is race-free: the backup is opened first, the fd held, the name unlinked, and the target re-checked. If it changed, the old bytes are re-created under the backup name from the fd (the coordinator addendum replaced the plan's accepted race; no `shortcut:` comment).

## Commit
7f6c7ae fix(safety): a failed overwrite drops its backup link only while it is the original (RT-34)

## Files
- src/unrm/cli/safety.py: `_overwrite` handler plus new `_drop_twin_backup`
- tests/cli/test_safety.py: `test_failed_overwrite_drops_twin_backup` (dir_fd x changed), `test_failed_overwrite_race_keeps_old_bytes` (dir_fd)
- docs/review/red-team.md: RT-34 leftover recorded as fixed

## Red before fix
`assert ['f.sh', 'f.sh.unrm-bak-<ts>'] == ['f.sh']` (changed=False, both dir_fd modes); the race test failed because no cleanup ran at all. The changed=True cases passed before and after (keep rule).

## Gates
pytest 651 passed; ruff check, ruff format --check, mypy src all clean.

## Deviations
- Race closed per the coordinator addendum instead of the plan's accepted race.
- A failed re-create (e.g. disk still full) after the unlink in the race window is reported in the item error ("could not be re-created"); there is no further fallback.
