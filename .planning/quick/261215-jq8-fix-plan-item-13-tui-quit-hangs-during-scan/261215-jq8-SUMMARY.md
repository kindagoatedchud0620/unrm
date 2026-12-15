---
phase: quick-261215-jq8
plan: 01
status: complete
commits: 1
plan_head_before: 4243daa
plan_head_after: 6cde00b
actuals:
  tasks: 2
  commits: 1
---

# Quick 261215-jq8: TUI quit stops the scan inside a big transcript (RT-36)

Scanner.scan_file takes an optional `tick`, called once per decoded record. core.scan binds it as `partial(progress, i, len(found))`, so the TUI's existing cancel check runs mid-transcript. app.py is unchanged.

## Verification
- RED at HEAD: the rewritten test_quit_cancels_scan failed at `stopped.wait(5)` (5.6 s).
- GREEN: passes 5 of 5 consecutive runs (0.45-0.91 s each).
- Full gates: pytest 472 passed, ruff check clean, ruff format --check clean, mypy src clean.
- Commit 6cde00b touches exactly 5 files, with the Co-Authored-By trailer. Not pushed.

## Deviations from Plan
None. The plan was executed as written.

## Known Stubs
None.
