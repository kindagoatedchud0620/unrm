---
phase: quick-261216-cib
plan: 01
status: complete
commits: 1
plan_head_before: cced382
plan_head_after: b51b893
requirements: [handoff-item-13]
key-files:
  modified:
    - src/unrm/cli/commands.py
    - tests/cli/test_finding.py
    - docs/review/fix-plan.md
---

# Quick 261216-cib: real path finds files logged through a symlinked folder (item 13)

`_lookup` now tries `_real_matches` after the direct match and before the suffix fallback. It resolves only log keys that have a component named like the arg's last one, with non-strict `os.path.realpath`, so deleted files in an existing symlinked folder match.

## Commit
- b51b893 fix(cli): a real path finds files logged through a symlinked folder (item 13)

## Tests
Red first (4 failed, 1 passed on the real_path selection), then 5 passed. Full suite 624 passed; ruff check, ruff format --check and mypy src all clean.

## Deviations from Plan

**1. [Rule 1 - Conflict] test_stale_pwd_never_widens changed**
- The plan requires `restore x` from the physical cwd to pick link/x. The existing test had the same cwd (physical) with a stale PWD and asserted "2 files match". Realpath of `x` is the same in both, so both cannot hold.
- Fix: the assertion now expects exit 0 and the single path `{key}/x` (never other/x). The stale PWD is still ignored.

## Known Stubs
None.
