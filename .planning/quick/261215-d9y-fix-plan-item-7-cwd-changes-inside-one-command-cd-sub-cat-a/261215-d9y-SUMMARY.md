---
phase: quick-261215-d9y
plan: 01
subsystem: engine/bash
tags: [rt-28, bash-parser, cwd, subshell, pushd]
status: complete
key-files:
  modified:
    - src/unrm/engine/bash.py
    - tests/engine/test_bash.py
    - tests/engine/test_redteam.py
commits: 1
plan_head_before: 5c56162
plan_head_after: 7275800
actuals:
  tasks: 3
  commits: 1
---

# Quick 261215-d9y: RT-28 cwd moves inside one Bash command

The parser now follows `cd`, `pushd`, `popd` and `( … )` scopes within one command line. A move it cannot follow leaves the cwd unknown, and `git -C` no longer leaks its folder.

Commit: 7275800 `RT-28: follow cd, pushd, popd and ( ) subshells inside one Bash command` (bash.py, test_bash.py, test_redteam.py only; not pushed).

## What changed (bash.py)
- `_segments` returns `(tokens, ok, parens)`.
- `parse` keeps a `(cwd, dirs)` scope stack per `(`, popped at `)`. It also has the `sure`/`first` guard for `esac` and `()`.
- A new `_chdir` handles cd, pushd and popd, and is called from `_command` before the `not ok` branch.
- Comment-line parens are trimmed.
- The git block returns `outer`.

## RED evidence
- Task 1: the four-file test failed at HEAD (`a.txt` best was the Bash heredoc `new`, expected `keep`).
- Task 2, with Task 1 in place: the `case` param and the parse table failed (first failure: `git -C sub status && rm a.txt` gave `/w/p/sub/a.txt`). The other four new tests were already green after Task 1.
- After GREEN: 6 passed.

## Gates
- `uv run pytest -q`: 412 passed.
- `ruff check`, `ruff format --check` and `mypy src`: clean.

## Deviations from Plan
None. The plan was executed as written. Only two small placement choices were made in `_segments`: parens are accumulated for every operator token before the split check, and `ok` stays as before.

## Known residual
After an unfollowable cd, a tracked file that was really overwritten keeps its previous exact label with no stale marker. This is unchanged from HEAD (T-261215-d9y-05, accepted).

## Self-Check: PASSED
Commit 7275800 exists. The grep counts for `_chdir`, `scopes.pop()`, `return outer` and the comment trim are 1 each.
