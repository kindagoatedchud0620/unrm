# unrm

Local CLI + TUI that rebuilds files Claude Code wrote, edited or read, from Claude Code's own logs under `~/.claude/`, including files later removed by Bash (`rm`, `mv`, `sed -i`, `>`).

## Ground rules (non-negotiable; copy into every subagent brief)

1. **`~/.claude` is read-only.** Never write, move, rename, touch or delete anything under it. Open files read-only. Tests point `--claude-dir` at fixture folders, never at the real one.
2. **Real logs are private.** Never copy real transcript content into the repo, tests, docs, commits, demo GIFs, or agent reports. To show a shape, replace values, e.g. `"content": "<redacted 812 chars>"`.
3. **Zero network calls, no telemetry.**
4. **Restoring never destroys data.**
   - Default output: a new folder `./unrm-restored/<timestamp>/`, mirroring original paths.
   - `--in-place` only writes files that are currently missing, unless `--force` is given.
   - Overwriting an existing file (in place or in a `--to` folder) needs `--force` plus a y/N confirm in a terminal for each file (`a` = yes to the rest), and first keeps a `<name>.unrm-bak-<time>` copy. Without a terminal, `--force` is refused.
   - `--dry-run` is always available.
5. **Every path inside a transcript is untrusted input** (`..`, absolute paths, symlinks, odd encodings). Resolve it, then refuse anything that would land outside the chosen output root.
6. **Write our own code.** Read claude-file-recovery and wdhwg001/csift for ideas only; don't copy their code. If any snippet is adapted, keep its MIT notice.
7. **Ask the user first** before installing anything globally (Homebrew, uv, vhs), creating the GitHub repo, pushing, publishing to PyPI, or anything irreversible.
8. **README claims must be measured.** No made-up numbers, no unverified comparisons.

## Layout

```
src/unrm/engine/   scanner, event model, reconstruction (engine/api.py = frozen typed API)
src/unrm/cli/      Typer commands + restore safety layer
src/unrm/tui/      Textual app
tests/             pytest; tests/fixturegen.py builds synthetic ~/.claude trees in tests/fixtures/
docs/research/     log-format.md, teardown.md
docs/review/       red-team.md, verify.md, fresh-eyes.md
docs/design.md     architecture, API, CLI spec, test/speed plan
.claude/agents/    project subagents
PROGRESS.md        phase, done, next, blockers
```

## Commands

```
uv sync                         # install deps into .venv
uv run pytest -q                # full test suite
uv run ruff check . && uv run ruff format --check .
uv run mypy src
uv run unrm --claude-dir tests/fixtures/<tree> list
```

Never merge red: full pytest + ruff must pass after each merge.
