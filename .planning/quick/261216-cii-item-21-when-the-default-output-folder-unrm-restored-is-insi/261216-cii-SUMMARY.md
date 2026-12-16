---
phase: quick-261216-cii
plan: 01
subsystem: cli
tags: [restore, git, hint]
status: complete
requirements: [HANDOFF-21]
key-files:
  modified:
    - src/unrm/cli/commands.py
    - tests/cli/test_commands.py
actuals:
  tasks: 2
  commits: 1
commits: 1
plan_head_before: edda63d8edbe3e3376625f21b124d025bb302bf2
plan_head_after: 91c19ca
---

# Phase quick-261216-cii Plan 01: gitignore hint on default restore Summary

`unrm restore` prints one stderr line, `unrm: output is inside a git repo; add unrm-restored/ to .gitignore or use --to`, after a default-root restore that wrote files inside a git tree (a `.git` folder or file at the cwd or any parent, found with `os.path.exists`; no git command is run).

## Red / green

- Red: `-k "git_hint or gitignore"` gave 2 failed (`test_restore_hints_gitignore_in_git_tree[dir]`, `[file]`) and 1 passed (`test_restore_no_git_hint_when_not_needed`).
- Green: the same selection passes, and the full suite is 641 passed.

## Gates

pytest -q (641 passed), ruff check, ruff format --check, mypy src: all pass.

## Commit

91c19ca, touching src/unrm/cli/commands.py and tests/cli/test_commands.py only. Not pushed.

## Deviations from Plan

None. `ruff format` wrapped the `c.err.print` call to stay within 100 columns.

## Self-Check: PASSED
