# unrm progress

**Phase:** 4 — Verify (red-team, verifier, fresh-eyes running in parallel)

## Done
- Phase 0–2: skeleton, recon (docs/research/), design + critic revisions (docs/design.md), frozen APIs.
- Phase 3: fixtures (55 scenarios), engine, CLI + safety layer, TUI — all merged to main.
  222 tests green, ruff + mypy clean.
- First real-log numbers (engine-builder, read-only): scan median 1.38 s warm (target ≤ 2.0 s);
  verify 525/534 = 98.3% exact (to be investigated by verifier).

## Next
- Triage Phase 4 findings → fix tasks → repeat until red-team items fixed/accepted, mismatches explained.
- Phase 5: README, demo, CI, packaging → GATE 2.

## Known issues
- `restore --dry-run` output doesn't say clearly that nothing was written.
- R8 rewind/branch barrier not implemented.
- cleanupPeriodDays default (30) unverified.
