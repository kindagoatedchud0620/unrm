---
phase: quick-261216-ci9
plan: 01
status: complete
commits: 1
plan_head_before: d523562f76e1568c2a10dc739c409a19e7b1c4ee
plan_head_after: c41705f
key-files:
  modified:
    - src/unrm/cli/commands.py
    - tests/cli/test_commands.py
    - docs/review/fix-plan.md
---

# Quick 261216-ci9: usage errors honour --json (item 11)

`unrm --json nosuch`, `unrm nosuch --json`, `unrm --json --bogus` and `unrm list --json --bogus` now print one `{"error", "code": 2}` object on stdout, with empty stderr and exit 2. Without `--json`, Typer's stderr box is unchanged. `--help` and `--version` still work with `--json`.

## What changed

- `_JsonErrors.make_context` reads `--json` from the raw argv before the first `--`, stores it in `ctx.meta["unrm.json"]`, and turns root parse errors into JSON.
- `_JsonErrors.invoke` uses the same flag and no longer looks at `Ctx.json`.
- `_usage_json` goes through `_emit_json`, which now accepts `Ctx | None` and writes to `sys.stdout` when there is no Ctx. Hostile characters in the echoed token stay escaped (T-261216-ci9-01).
- 4 new `_JSON_ERRORS` rows. Red before the fix (4 failed, 18 passed); 22 passed after.
- One Follow-ups line in `docs/review/fix-plan.md`.

## Typer internals

None needed. The flag comes from the raw argv in the root `make_context`, which is public Click API. The private `ctx._protected_args` was not used.

## Known limit

A `--json` token used as an option value (for example `--glob --json`) also counts as the flag. It only changes the error format, never the exit code. A `shortcut:` comment marks it.

## Deviations

Rule 3: the shortcut comment broke ruff E501 (line over 100), so I wrapped it onto two lines.

## Gates

`uv run pytest -q`: 617 passed. `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy src` all pass.

## Note for window A

Item 11, commit c41705f, files: `src/unrm/cli/commands.py`, `tests/cli/test_commands.py`, `docs/review/fix-plan.md`.

## Self-Check: PASSED
