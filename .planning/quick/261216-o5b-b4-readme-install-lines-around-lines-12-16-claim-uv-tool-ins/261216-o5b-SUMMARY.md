---
phase: quick-261216-o5b
plan: 01
status: complete
---

# Quick 261216-o5b: README install lines (B4) Summary

README Install section and docs/launch.md now say unrm isn't on PyPI yet and give `uv tool install .` / `pipx install .` from a clone. The PyPI-name installs and `uvx unrm` are gone.

- README.md: lines 9-17 replaced line for line (still 194 lines); Accuracy section unchanged.
- docs/launch.md: lines 26, 34, 59 fixed (coordinator addendum).
- Verify command printed OK. pytest (651 passed), ruff check, ruff format --check and mypy src all pass.
- No install command was run. Nothing pushed.

## Deviations from Plan

None beyond the coordinator addendum (docs/launch.md added to the commit).
