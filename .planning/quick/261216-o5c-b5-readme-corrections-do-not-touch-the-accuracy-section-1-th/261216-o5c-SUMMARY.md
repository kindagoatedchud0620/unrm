---
phase: quick-261216-o5c
plan: 01
status: complete
commits: 1
plan_head_before: 1999406b28e194cff8d35e5d58ef7f3e410002a0
plan_head_after: 8452712
actuals:
  tasks: 1
  commits: 1
---

# Quick 261216-o5c: README corrections (fix-plan 26)

Corrected the README headline, /rewind contrast, removed-by, git clean, in-place/overwrite, cleanupPeriodDays and scripts claims so they match the code and the cited docs.

Commit 8452712 touches README.md, docs/launch.md, src/unrm/cli/commands.py and tests/cli/test_commands.py.

## Deviations from Plan

- [Coordinator addendum] The /rewind headline claim was dropped; docs/launch.md got the same treatment (lines 11, 30, 38, 42) with the checkpointing link.
- [Coordinator addendum] The `restore --help` epilog now says "(a = yes to the rest)"; one assertion added to `test_help_epilog_and_metavars`.

Plan verify command printed OK. Gates: pytest (651 passed), ruff check, ruff format --check, mypy src all pass. Accuracy section and .github untouched.

## Known Stubs

None.

## Self-Check: PASSED
