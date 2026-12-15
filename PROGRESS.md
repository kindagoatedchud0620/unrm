# unrm progress

**Phase:** Pushed to private repo kindagoatedchud0620/unrm; CI green on macOS/Linux/Windows x py3.10–3.13. Not yet published to PyPI.

## Done
- Phases 0–3: skeleton, recon, design (Gate 1 approved), fixtures, engine, CLI + safety, TUI.
- Phase 4: 3 review rounds (red-team, verifier, fresh-eyes) and 5 fix rounds. All RT items fixed except
  RT-14/RT-15 (accepted, with reasons); every verify mismatch explained.
- Phase 5: README (measured numbers), CHANGELOG, demo tape (fixture data, not rendered),
  launch drafts (not posted), CI matrix, trusted-publishing release workflow (not run).
- 352 tests green; ruff + mypy clean.

## Measured (2026-12-11, real logs, read-only)
- verify: 572/575 exact = 99.5%; full-content sources 555/557 = 99.6%; 3 mismatches = files changed outside Claude Code.
- `unrm list --json` warm median 1.76 s (target ≤ 2.0 s; rival CFR list-files 2.93 s on the same logs earlier).

## Blockers (need the user)
- GitHub owner/repo name, copyright holder name, vhs install for the GIF, PyPI trusted-publisher setup.
