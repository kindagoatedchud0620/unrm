---
phase: quick-261216-cif
plan: 01
status: complete
commits: 1
commit: e8d86dc
files:
  - tests/engine/test_redteam.py
  - src/unrm/engine/records.py
  - docs/design.md
---

# Quick 261216-cif: item 18 (U+FFFD in Write/Edit text)

Write branch of records.py now drops a logged originalFile that `_lossy()` flags (`base = None`), so a lossy original no longer becomes an exact originalFile version. Text Claude wrote (Write content, Edit new_string) stays exact; tests pin it.

## Red run

`uv run pytest -q tests/engine/test_redteam.py -k fffd` before the fix: 1 failed, 4 passed. Only `test_write_with_fffd_stays_exact[lossy]` failed: versions were `[originalFile, Write]` instead of `[Write]` (the originalFile version held U+FFFD text, labelled exact, so a wrong exact). `[new]`, `[own]`, and both `test_edit_adding_fffd_stays_exact` cases were green at HEAD.

## Fix

`src/unrm/engine/records.py`, Write branch, two lines before `ev("full", p, Source.WRITE, (body, base))`:
`if _lossy(base): base = None`. LOSSY_READ, LOSSY_EDIT, `_lossy`, Edit/MultiEdit/Read branches and replay.py untouched.

## Gates (all green)

- `uv run pytest -q`: 596 passed
- `uv run ruff check .`: all checks passed
- `uv run ruff format --check .`: 67 files already formatted
- `uv run mypy src`: no issues in 17 source files

## Deviations

None.

## For window A

item 18: e8d86dc; records.py Write branch now drops a lossy (U+FFFD) originalFile, which was emitted as an exact originalFile version (the Write counterpart of bug 5); Edit/MultiEdit/Read lossy rules unchanged; files: src/unrm/engine/records.py, tests/engine/test_redteam.py, docs/design.md
