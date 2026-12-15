---
phase: quick-261215-da1
plan: 01
subsystem: engine
tags: [records, read, utf8, rt-30]
status: complete
commits: 1
plan_head_before: 10aa68fa28a39177aa1aa62acba03df900b5123e
plan_head_after: 8b0b8e1555ca06fea4601b67262e6b723d3e6a85
actuals:
  tokens: 3000
  tasks: 3
  commits: 1
key-files:
  modified:
    - src/unrm/engine/records.py
    - tests/engine/test_redteam.py
    - docs/review/red-team.md
---

# Quick 261215-da1: Lossy Reads (U+FFFD) are unknown, not exact (fix-plan #10, RT-30)

A Read whose logged text contains U+FFFD now yields a version with quality unknown and the note "read showed replacement characters; file is probably not UTF-8", on both the toolUseResult and the tool_result text paths, for full and ranged reads. No snapshot is recorded.

## What changed
- `records.py`: `LOSSY_READ` constant; guard in `_read` after `body = f["content"]` (toolUseResult path) and after the R5 truncation check (tool_result path). Both emit `ev("unknown", p, Source.READ, note=LOSSY_READ)` and return. 3 hunks; Write/Edit branches, replay.py and core.py untouched.
- `test_redteam.py`: RT-30 / fix-plan 10 section: `test_lossy_read_unknown` (2 paths x full/range), `test_normal_read_stays_exact` (2 paths), `test_lossy_read_after_write_keeps_best`.
- `red-team.md`: RT-30 status sub-bullet (U+FFFD half fixed; CRLF/UTF-16 half still needs a real Claude Code check, not done here). Box left unticked.

## RED evidence
- With only the constant and tests added: all 4 `test_lossy_read_unknown` items failed (EXACT/PARTIAL), history test failed (best was the lossy Read), normal tests passed.
- After the toolUseResult guard only: the 2 `tool_result` items still failed. After the second guard: all 7 pass.
- Tasks 1 and 2 were committed together (one atomic commit as required); tests were written for both paths up front, then guards added one at a time.

## Deviations from Plan
- Process slip, no code impact: a chained command failed at a `sed` step (line-length fix on a comment), and the following `git commit` ran anyway with one ruff E501 outstanding. Fixed by shortening the comment and amending the unpushed commit (8b0b8e1). All gates were re-run green afterwards. Final history: exactly one new commit.

## Gates
pytest 440 passed; ruff check and format --check clean; mypy src clean.

## Residual risks
- An Edit or MultiEdit whose logged originalFile/oldString already contains U+FFFD still yields exact. Write/Edit handling was out of scope; a follow-up item would need to decide it.
- The CRLF/UTF-16 half of RT-30 is still unverified (needs a real Claude Code run).
- A valid UTF-8 file that really contains U+FFFD is downgraded to unknown (safe direction; `shortcut:` comment in code).

## Known Stubs
None.

## Self-Check: PASSED
Commit 8b0b8e1 is HEAD and touches exactly the three planned files; nothing pushed.
