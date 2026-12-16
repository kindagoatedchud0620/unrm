---
phase: quick
plan: 261216-cia
type: execute
wave: 1
depends_on: []
files_modified:
  - src/unrm/cli/commands.py
  - tests/cli/test_commands.py
autonomous: true

must_haves:
  truths:
    - "`unrm restore <p> --in-place --project=~/x` (tilde not expanded by the shell) writes the missing file under $HOME/x instead of refusing it as outside --project"
    - "`unrm restore <p> --to=~/out` writes under $HOME/out and never creates a literal `~` folder in the cwd"
    - "`unrm restore x --in-place` with no --project exits 2 and stderr says `--in-place needs --project <folder>, e.g. --project .`, with no Click 'Invalid value' box"
    - "with --json the same missing-project error is one JSON object on stdout (existing _JSON_ERRORS case stays green)"
    - "log paths are never tilde-expanded: only the user's own --project/--to arguments are"
  artifacts:
    - path: src/unrm/cli/commands.py
      provides: "restore_cmd expands ~ in --project and --to; plain _fail(USAGE) message for --in-place without --project"
    - path: tests/cli/test_commands.py
      provides: "two tests, HOME/USERPROFILE monkeypatched to tmp, red before the fix"
  key_links:
    - from: src/unrm/cli/commands.py
      to: src/unrm/cli/safety.py
      via: "restore_cmd passes the expanded project/to into safety.plan_restore (which only calls os.path.abspath and would otherwise make cwd/~/x)"
---

<objective>
Item 12 (HANDOFF.md) plus window A's finding (b), both in `unrm restore`.

1. `--project=~/x --in-place` is refused as "outside --project" and `--to=~/out` writes into a literal `./~/out`, because the shell does not expand `~` after `=` and `safety.plan_restore` / `safety._in_place_target` only call `os.path.abspath` on the value. `_in_project` in commands.py already expands `~` for matching, so the file is found but then refused. Fix: expand `~` once at the CLI boundary in `restore_cmd`, for `project` and `to`.
2. `restore x --in-place` without --project prints Click's "Invalid value for --project: ..." box. Replace it with a plain usage error: `--in-place needs --project <folder>, e.g. --project .` (exit 2 = USAGE).

Reproduced at HEAD d4d19b1 with a scratch test (fake engine, HOME=tmp): in-place gives exit 3 with reason "path is outside --project or not safe to write"; `--to=~/out` exits 0 but creates `work/~`; no-project prints the Invalid value box.

Output: one commit on fix/bugs-8-22, a red-then-green test pair, all four gates green.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@./CLAUDE.md
@./HANDOFF.md
@.planning/STATE.md

Ground rules (CLAUDE.md, non-negotiable): ~/.claude is read-only; never put real log content in the repo, tests, commits or reports; no network; restore never destroys data; every log path is untrusted; ask before pushing or installing. Work only in /Users/keelthebananapeel/unrm-b (never touch /Users/keelthebananapeel/unrm). Never push.

Code facts (HEAD d4d19b1, line numbers approximate because earlier batch items 261216-ci8/ci9 also edit commands.py):
- `src/unrm/cli/commands.py` `restore_cmd` (~line 677): options `to: Path | None` and `project: Path | None`; first lines after `c = _get(ctx, as_json)` are the missing-project check (a `typer.BadParameter` with `param_hint="--project"`), then the `--in-place` + `--to` check (leave that one as it is).
- `_fail(c, code, msg)` (~line 185) prints `unrm: <msg>` on stderr, or one JSON object on stdout when JSON is on, then exits with `code`. `USAGE = 2`.
- `_in_project` (~line 280) already calls `os.path.expanduser` on project; leave it (list/missing/show rely on it).
- `safety.plan_restore` and `safety._in_place_target` take the Path as given. Do NOT expand there: safety also handles log paths, and log paths are untrusted (rule 5) and must never be tilde-expanded.
- Tests: `tests/cli/test_commands.py` has the `env` fixture (tmp claude dir, cwd = tmp/work, FakeEngine), `run(*args)`, `js(r)`, and `test_restore_in_place` (~line 188) as the pattern for an in-place record (`paths.canon(...)`, `eng.index.files[p] = record(p, [ver(p, b"...")])`). `/proj/src/gone.py` in the fake index restores as exact. `_JSON_ERRORS` already has `["restore", "x", "--in-place", "--json"]` expecting exit 2 and empty stderr; `test_restore_in_place` asserts exit 2 for missing --project. Both must stay green.
</context>

<tasks>

<task type="auto" tdd="true">
  <name>Task 1: Red tests for ~ expansion and the missing --project message</name>
  <files>tests/cli/test_commands.py</files>
  <behavior>
    - test_restore_expands_tilde_in_project_and_to: with HOME and USERPROFILE (Windows' expanduser reads USERPROFILE) set to tmp_path/"home", and a record for canon(home/x/new.txt) in the fake index, `restore <p> --in-place --project=~/x --json` exits 0, the item action is "create", and home/x/new.txt holds the record's bytes. Then `restore /proj/src/gone.py --to=~/out --json` exits 0, home/out/proj/src/gone.py is a file, and work/"~" does not exist.
    - test_in_place_without_project_says_how: `restore x --in-place` exits 2, `--in-place needs --project <folder>, e.g. --project .` is in r.stderr, and "Invalid value" is not in r.output.
  </behavior>
  <action>Add the two tests right after test_restore_in_place, using the existing env fixture, run, js, record, ver and paths.canon (no new helpers, no new fixtures). Use monkeypatch.setenv for HOME and USERPROFILE, both pointing at tmp_path/"home" (create home/x first). Pass the options in the `--project=~/x` and `--to=~/out` single-argument form, because that is the form the shell leaves unexpanded. All data is synthetic; no real log content. Run the two tests and confirm they FAIL at HEAD (expected: in-place gives exit 3 with a skip: unsafe path item; the no-project case shows Click's Invalid value box). Do not fix anything in this task.</action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q tests/cli/test_commands.py -k "expands_tilde or without_project_says" ; test $? -ne 0</automated>
  </verify>
  <done>Both new tests exist and fail at HEAD for the reasons above (red recorded in the SUMMARY).</done>
</task>

<task type="auto">
  <name>Task 2: Expand ~ in restore --project/--to and print the plain message; gates; commit</name>
  <files>src/unrm/cli/commands.py</files>
  <action>In restore_cmd, right after `c = _get(ctx, as_json)`, replace `to` and `project` with their `Path.expanduser()` result when they are not None (two plain lines, one short comment: the shell leaves ~ unexpanded after `=`). Then replace the typer.BadParameter raise for in_place with project None by `_fail(c, USAGE, "--in-place needs --project <folder>, e.g. --project .")`, keeping the `if in_place and project is None` condition. Leave the `--in-place and --to` BadParameter, `_in_project`, the RESTORE_EPILOG text and everything in safety.py unchanged (safety's ValueError is an internal guard, and safety must never expand ~ because it also sees log paths). Then run the two new tests (green), and the four gates as separate commands. Commit once on fix/bugs-8-22 with message `fix(cli): expand ~ in restore --project/--to; plain message for --in-place without --project (item 12)`, a body of 1-2 lines naming A's finding (b), ending with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Stage only src/unrm/cli/commands.py and tests/cli/test_commands.py (COORD.md stays uncommitted). Do not push.</action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q tests/cli/test_commands.py -k "expands_tilde or without_project_says or restore_in_place or json_errors_on_stdout" && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy src</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && test "$(grep -c 'needs --project <folder>, e.g. --project \.' src/unrm/cli/commands.py)" -eq 1  # [HEAD=0 EXPECT==1]</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && CODE="$(grep -v '^\s*#' src/unrm/cli/commands.py)" && test "$(grep -c 'requires --project' <<<"$CODE")" -eq 0  # [HEAD=1 EXPECT==0]</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && MSG="$(git log -1 --format=%B)" && grep -q 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>' <<<"$MSG" && test -z "$(git status --porcelain -- src tests)"</automated>
  </verify>
  <done>Both new tests pass; the full suite, ruff check, ruff format --check and mypy src all pass; one commit on fix/bugs-8-22 touching only the two files; nothing pushed.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| user CLI args -> restore planner | --project/--to are typed by the local user; expanding ~ there is what a shell would do |
| transcript paths -> safety layer | log paths are untrusted and must never be tilde-expanded |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261216-cia-01 | Tampering | safety.plan_restore / _in_place_target | high | mitigate | Expansion happens only in restore_cmd on the two user options; safety.py is not edited, so a log path starting with ~ is still treated literally and confined to the chosen root |
| T-261216-cia-02 | Tampering | --to=~/out writing a literal ./~ folder in cwd | low | mitigate | Expanded before plan_restore; test asserts work/~ does not exist |
| T-261216-cia-03 | Elevation | --in-place target outside the expanded --project | medium | accept | Unchanged containment: _in_place_target still refuses anything not strictly under the (now correct) project folder; only missing files are written without --force |
</threat_model>

<verification>
- The two new tests go red at HEAD (Task 1) and green after the fix (Task 2).
- Existing `test_restore_in_place` and the `_JSON_ERRORS` case for `restore x --in-place --json` stay green (exit 2, JSON on stdout, empty stderr).
- Gates: uv run pytest -q; uv run ruff check .; uv run ruff format --check .; uv run mypy src.
</verification>

<success_criteria>
- `--project=~/x --in-place` restores the missing file under $HOME/x.
- `--to=~/out` writes under $HOME/out, with no `./~` folder.
- `restore x --in-place` alone prints `unrm: --in-place needs --project <folder>, e.g. --project .` and exits 2.
- One commit, two files, not pushed.
</success_criteria>

<output>
Create `.planning/quick/261216-cia-item-12-plus-a-s-finding-b-project-x-in-place-is-wrongly-ref/261216-cia-SUMMARY.md` when done (record the red output from Task 1, the commit hash, and the files touched, so window A can be told in one line).
</output>
