---
phase: quick-261216-ci6
plan: 01
subsystem: cli-safety-docs
tags: [RT-14, rule-4, tests]
requirements: [RT-14]
status: complete
commits: 1
plan_head_before: e8d86dccd831f874c06dbf4bdace49abed2d2d87
plan_head_after: 8e0f2dfbd508ab406638ea0dd93473489ee69545
actuals:
  tasks: 2
  commits: 1
---

# Quick 261216-ci6: RT-14, reword CLAUDE.md rule 4 to match the code

Per the user decision of 2026-12-16 (keep the code), CLAUDE.md rule 4 now says what the code does. A new 8-case CLI test locks it in. RT-14 is ticked. No source change.

**Commit:** 8e0f2df

## Changes
- `CLAUDE.md`: rule 4 middle sub-bullets reworded (`--in-place` writes missing files unless `--force`; overwrites need `--force` + per-file y/N in a terminal, `.unrm-bak-<time>` copy first, `--force` refused without a terminal).
- `tests/cli/test_commands.py`: `test_no_overwrite_without_force_and_confirm` (mode in_place/to x no-force / force-no-tty / force-declined / force-default-no = 8 cases).
- `docs/review/red-team.md`: RT-14 ticked, Status line added.

## Mutation red check
- M1 (confirm gate skipped in `_apply_items`): 4 failed
- M2 (`elif force:` always true in `plan_restore`): 2 failed
- M3 (both terminal checks removed in commands.py): 2 failed
- All reverted; `git diff -- src` empty before commit.

## Gates
pytest 604 passed; ruff check clean; ruff format --check clean; mypy src clean.

## Deviations from Plan
None. (CLAUDE.md's old sub-bullet wording differed slightly from the plan's description of it, but the two sub-bullets named were replaced as specified.)

## Known Stubs
None.

## Self-Check: PASSED
