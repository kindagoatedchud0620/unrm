---
phase: quick-261216-cih
plan: 01
status: complete
commits: 1
plan_head_before: 23f926b
plan_head_after: edda63d
actuals:
  tasks: 1
  commits: 1
---

# Quick 261216-cih: README "What unrm does not restore"

Added a short README section between "Honest limits" and "Accuracy" listing what unrm does not restore: file mode and exec bit, modification times, symlinks, empty folders.

Facts re-checked in src/ (rule 8): `_write_tmp` opens with 0o666 (umask applies, no chmod); `_overwrite` chmods the temp file to the replaced file's `S_IMODE`; no `utime` or `os.symlink` anywhere in src; folders made only as parents of restored files. All matched the plan.

Commit: edda63d (README.md only). Gates: pytest 638 passed, ruff check, ruff format --check, mypy src all pass.

## Deviations from Plan

None. Insertion point found by text, since main had changed "Honest limits".
