# unrm progress

**Phase:** 4 — Verify, round 2 (red-team + verifier re-checking @0eb681c)

## Done
- Phases 0–3: skeleton, recon, design (Gate 1 approved), fixtures, engine, CLI + safety, TUI.
- Phase 4 round 1: red-team (17 items), verifier (8 mismatches explained), fresh-eyes (22 items).
- Fix rounds: engine ×2, CLI/TUI ×1, all merged. RT-14/RT-15 accepted with reasons (docs/review/red-team.md).
- Lead fixes: UNC canon idempotence, same-second restore roots, CLAUDE_CONFIG_DIR default,
  retention default 30 verified in Claude Code docs, design doc superseded text marked.
- Phase 5 prep: CI matrix + trusted-publishing release workflow (written, not run), release smoke test.
- 309 tests green; ruff + mypy clean.
- Real-log numbers (engine round 2): verify 99.19% (491 checked), stale_match 215; `list --json` 1.84 s median.

## Next
- Close remaining review items → Phase 5: README, demo tape, CHANGELOG, launch drafts → GATE 2.

## Blockers
- none
