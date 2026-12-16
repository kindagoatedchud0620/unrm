---
phase: quick-261216-cij
plan: 01
type: execute
wave: 1
depends_on: ["261216-ci8", "261216-ci9", "261216-cia", "261216-cii"]
files_modified:
  - src/unrm/cli/commands.py
  - tests/cli/test_commands.py
  - docs/review/fix-plan.md
autonomous: true

must_haves:
  truths:
    - "In the human restore plan (dry run or real), a stale-by command in the note column is cut by cmd_view to its first line, at most 60 visible characters ending in an ellipsis, unless -v is given; with -v the whole command shows. This holds for both note builders: the plain stale note (older than last change) and the --at note (stale at T)"
    - "restore --json keeps the whole command in each item's reason, as list/show --json keep whole commands"
    - "unrm restore --help shows the usage line `[OPTIONS] PATH...`, with no braces and no lowercase paths"
    - "A bare `unrm restore` with no paths is still a usage error: exit 2, nothing written; with --json it still prints a JSON error with code 2"
  artifacts:
    - path: src/unrm/cli/commands.py
      provides: "class _RestoreCommand(TyperCommand) with collect_usage_pieces; restore registered with cls=_RestoreCommand; paths Argument with metavar PATH; full flag in restore_cmd passed to stale_note and _at_notes"
    - path: tests/cli/test_commands.py
      provides: "test_restore_plan_shortens_stale_command_unless_verbose, test_restore_usage_says_path"
    - path: docs/review/fix-plan.md
      provides: "two Follow-ups lines (TUI restore notes still full; show usage still braced)"
  key_links:
    - from: src/unrm/cli/commands.py
      to: src/unrm/cli/text.py
      via: "restore_cmd -> stale_note(r, full) / _at_notes(..., full) -> what(v, full) -> cmd_view(cmd, full)"
    - from: src/unrm/cli/commands.py
      to: src/unrm/cli/commands.py
      via: "app.command('restore', cls=_RestoreCommand) -> collect_usage_pieces -> help usage line and usage-error box"
---

<objective>
Fix window A's findings (a) and (c) for the `restore` command, in one commit.

(a) The restore plan's note column prints the whole stale-by command, which can be hundreds of characters (FT#3: real removing commands have a median of 828). `missing` and `show` already cut commands with `cmd_view(cmd, full=verbose>0)`. Make the restore plan do the same.

(c) `unrm restore --help` shows the usage line as `[OPTIONS] {paths}...`. Make it `[OPTIONS] PATH...`. Don't change what a bare `unrm restore` (no paths) means: it stays a usage error with exit 2.

Purpose: a dry-run plan stays readable, and the usage line no longer looks like an unfilled template.
Output: two red-then-green tests in tests/cli/test_commands.py, a small edit in src/unrm/cli/commands.py, two Follow-ups lines in docs/review/fix-plan.md, one commit.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@CLAUDE.md
@HANDOFF.md
@.planning/STATE.md
@src/unrm/cli/commands.py
@src/unrm/cli/text.py
@tests/cli/test_commands.py
@tests/cli/fakes.py

Repo: /Users/keelthebananapeel/unrm-b, branch fix/bugs-8-22, a git worktree. Work only in that folder. Never touch /Users/keelthebananapeel/unrm (window A's checkout).

Ground rules from CLAUDE.md (non-negotiable; copy into any subagent brief):
1. ~/.claude is read-only. Tests point --claude-dir / UNRM_CLAUDE_DIR at fixture folders, never at the real one.
2. Real logs are private. No real transcript content in the repo, tests, docs, commits or reports. Use synthetic commands like the ones below.
3. No network calls, no telemetry.
4. Restoring never destroys data. Default output is a new ./unrm-restored/<time>/; --in-place writes only missing files; overwriting needs --force plus a confirm; --dry-run always works.
5. Every path inside a transcript is untrusted input.
6. Write our own code.
7. Ask the user before installing anything globally or pushing. Do not push.
8. README claims must be measured.

Batch ordering: this item runs after 261216-ci8, ci9, cia and cii on the same checkout. Those items edit restore_cmd, _JsonErrors and the restore plan code in commands.py, so line numbers will have moved. Find each edit point by its text, not by line number, and keep their changes as they are.

What is there now (read once, verified at planning time):
- text.py: cmd_view(cmd, full=True) cuts to the first line and at most CMD_WIDTH=60 visible characters, ending in an ellipsis, when full is False. It cleans before cutting. what(v, full=True) wraps it in backticks. stale_note(rec, full=True) gives "older than last change (`cmd` at <local time>)".
- commands.py show_cmd already does it right: `full = c.verbose > 0`, then `stale_note(rec, full)` and `cmd_view(v.command, full)`. _print_files passes `c.verbose > 0` to _removed_text.
- commands.py restore_cmd builds the plan's notes dict before the JSON/table branch. It calls _at_notes(r, v, at_dt) for --at, and stale_note with no full argument for the plain stale case, so both default to the whole command. _at_notes calls what(unk) with no full argument. The notes become PlannedWrite.reason, which both _print_plan (note column) and _plan_json ("reason") show.
- The out Console is 1000 columns wide when stdout is not a tty (CliRunner), so a long note does not fold in tests.
- Typer 0.29 renders a required argument in the usage line as {name}, plus "..." when nargs is not 1 (typer/core.py TyperArgument._usage_display_name). The Typer docs say curly braces mark a required argument. A metavar alone gives {PATH}..., not PATH... (checked on a throwaway Typer app). TyperCommand.collect_usage_pieces builds the usage line, both for --help and for the usage-error box. Overriding it in a TyperCommand subclass passed as cls= to app.command gives "[OPTIONS] PATH..." and keeps the argument required (checked: bare call still exits 2 with "Missing argument 'PATH'.").
- Today a bare `unrm restore` exits 2 with "Missing argument 'paths'." (plain), and with --json prints {"error": "Missing argument 'paths'.", "code": 2}.
- tests/cli/test_commands.py helpers: env fixture (work dir, FakeEngine), run(*args), js(result), _plain(text) strips ANSI. fakes.ver(path, content, quality=, source=, minutes=, command=) stamps T0 = 2026-12-01T12:00Z plus minutes; fakes.record(path, versions). test_long_command_shortened_unless_verbose and test_restore_at_after_unknown_notes_stale (with _at_index) are the patterns to copy.
</context>

<tasks>

<task type="tracer" tdd="true">
  <name>Task 1: Restore plan notes cut stale commands unless -v (finding a)</name>
  <files>tests/cli/test_commands.py, src/unrm/cli/commands.py</files>
  <behavior>
    - A record whose best is stale by an UNKNOWN Bash (untracked write) version with a 364-character one-line command: `restore <path> --dry-run` shows "older than last change (`" followed by the first 59 characters of the command and an ellipsis, and the whole command does not appear in stdout
    - The same with the global -v: the whole command appears in stdout
    - A record with v1 at +20 min, the same long UNKNOWN command at +25 min and v2 at +29 min: `restore <path> --at 2026-12-01T12:26:00Z --dry-run` shows "stale at T: `" followed by the same cut, and the whole command does not appear; with -v the whole command appears
    - With --json (both cases) the item's "reason" still contains the whole command
  </behavior>
  <action>
RED: add test_restore_plan_shortens_stale_command_unless_verbose(env) to tests/cli/test_commands.py, next to test_long_command_shortened_unless_verbose. Build the records in the test with the fakes helpers, the way test_long_command_shortened_unless_verbose builds rec3 and _at_index builds b. Use the long synthetic command "sed -i " + "s/a/b/;" * 50 + " st.txt". Use the cut cmd[:59] + "…". Use two separate paths that are not suffixes of each other or of sample_index paths, for example /proj/st.txt for the plain stale case (set rec.stale_by to the sed version) and /q/at.txt for the --at case. Assert everything in the behavior block. The global -v goes before the command, as in run("-v", "restore", ...). Run the test and confirm it fails because the whole command is in the plain output. Record the failing assertion for the SUMMARY.

GREEN, in src/unrm/cli/commands.py:
- In restore_cmd, right after `c = _get(ctx, as_json)`, set a local `full = c.verbose > 0 or c.json`. Add a short trailing comment saying why JSON keeps the whole command: the reason is the only place the plan JSON carries it, and list/show --json keep whole commands too. c.json already includes the command's own --json because _get merges it.
- Pass full to the plain stale note, so the call becomes stale_note(r, full). This is the call in the `elif v is r.best and r.stale_by` branch.
- Give _at_notes a fourth parameter `full: bool`, use what(unk, full) inside it, and pass full from its one caller in restore_cmd.
- Do not touch text.py, _print_plan, _plan_json or the TUI. The TUI has no -v flag. Task 3 records it as a follow-up.

Choice made under Claude's discretion: JSON keeps the whole command. A machine consumer would otherwise lose it, because the plan JSON has no separate command field. This also leaves the existing JSON tests (test_stale_exact_marked_everywhere, test_restore_at_after_unknown_notes_stale) unchanged.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q tests/cli/test_commands.py -k "restore_plan_shortens_stale_command_unless_verbose or stale_exact_marked_everywhere or restore_at_after_unknown_notes_stale or long_command_shortened_unless_verbose"</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && set -o pipefail; grep -v '^\s*#' src/unrm/cli/commands.py | grep -c 'stale_note(r, full)'   [HEAD=0 EXPECT==1]</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && set -o pipefail; grep -v '^\s*#' src/unrm/cli/commands.py | grep -c 'what(unk, full)'   [HEAD=0 EXPECT==1]</automated>
  </verify>
  <done>The new test was red before the edit (the whole command was in the plain dry-run output) and is green after. The three existing stale and long-command tests still pass. Human plan notes show the 60-character cut, -v shows the whole command, and --json reasons keep the whole command.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 2: restore usage line says PATH..., and a bare restore is still a usage error (finding c)</name>
  <files>tests/cli/test_commands.py, src/unrm/cli/commands.py</files>
  <behavior>
    - `restore --help` (plain text via _plain) contains "[OPTIONS] PATH..." and contains neither the braced lowercase name nor "{PATH}"
    - A bare `restore` (no paths) exits 2. Its output (r.output, through _plain) contains "[OPTIONS] PATH..." and "Missing argument 'PATH'", and the work dir is still empty
    - A bare `--json restore` prints JSON with code 2 and an error containing "Missing argument"
  </behavior>
  <action>
RED: add test_restore_usage_says_path(env) to tests/cli/test_commands.py, near test_help_epilog_and_metavars. Assert the behavior block. Get the work dir from env and assert list(work.iterdir()) == [] after the bare call. Run it and confirm it fails on the help usage-line assertion (Typer prints the braced lowercase name today). The JSON assertion already passes. It is there to pin what a bare restore means.

GREEN, in src/unrm/cli/commands.py:
- Extend the existing `from typer.core import TyperGroup` import to also import TyperCommand.
- Next to class _JsonErrors, add class _RestoreCommand(TyperCommand). Give it one line saying why: Typer 0.29 wraps a required argument in curly braces, which reads like an unfilled template. Override collect_usage_pieces(self, ctx: Any) -> list[str] to return super().collect_usage_pieces(ctx) with each piece's "{PATH}" replaced by "PATH". Annotate ctx as Any, the same way _JsonErrors.invoke does, so mypy accepts the override. With an older Typer that prints no braces, the replace changes nothing.
- Register restore with cls=_RestoreCommand in its existing @app.command("restore", ...) decorator. Keep the epilog argument as it is.
- On the paths parameter of restore_cmd, add metavar="PATH" to its typer.Argument and keep the help text. Keep the type list[str] with no default. Adding a default or making it optional would change what a bare restore means, and the item forbids that.
- Side effects, both accepted: the Arguments panel shows "PATH" (Typer adds "..." there only when no metavar is set), and the missing-argument error says 'PATH' instead of 'paths'. Exit code 2 and JSON code 2 stay the same. Leave show's usage alone. It is out of scope, and Task 3 records it.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q tests/cli/test_commands.py -k "restore_usage_says_path or help_epilog"</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && out=$(uv run unrm restore --help) && grep -c 'OPTIONS\] PATH\.\.\.' <<<"$out"   [HEAD=0 EXPECT==1]</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run unrm --claude-dir tests/fixtures restore >/dev/null 2>&1; echo $?   [HEAD=2 EXPECT==2 GUARD MUTATION: a default on the paths Argument (e.g. = []) makes a bare restore exit 1, nothing matched]</automated>
  </verify>
  <done>The new test was red before the edit and is green after. The restore help usage line reads "[OPTIONS] PATH...". A bare restore still exits 2 with nothing written, and with --json still prints a code-2 JSON error. The help epilog tests still pass.</done>
</task>

<task type="auto">
  <name>Task 3: Follow-ups line, all four gates, one commit</name>
  <files>docs/review/fix-plan.md</files>
  <action>
Per HANDOFF "Workflow per item" step 6 (this item has no RT number), add two bullets at the end of the "Follow-ups" list in docs/review/fix-plan.md. That list is under the heading that starts "## Follow-ups". Keep the existing bullets and any added by earlier batch items.
- The TUI restore confirm notes (src/unrm/tui/app.py) still show the whole stale-by command. The CLI restore plan cuts it to 60 characters unless -v (261216-cij).
- Only restore's usage line was changed to PATH...; `unrm show --help` still shows Typer's braced argument name (261216-cij).

Then run the four gates as separate commands and make sure all pass: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`. If ruff format complains, run `uv run ruff format` on the two changed Python files only, then re-check.

Make one commit on fix/bugs-8-22. Stage only src/unrm/cli/commands.py, tests/cli/test_commands.py and docs/review/fix-plan.md. Do not stage COORD.md, .planning/quick-batches or anything else that is untracked. Use a message like "fix(cli): restore plan cuts long stale commands unless -v; usage says PATH..." and in the body cite "A's findings (a) and (c)". End the message with the line "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>". Do not push. Put the commit hash and the three touched files in the SUMMARY, so the orchestrator can send window A its one-line note.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy src</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && msg=$(git log -1 --format=%B) && grep -c 'Co-Authored-By: Claude Opus 5.5' <<<"$msg"   [EXPECT==1 after commit]</automated>
  </verify>
  <done>All four gates are green. One new commit on fix/bugs-8-22 touches exactly src/unrm/cli/commands.py, tests/cli/test_commands.py and docs/review/fix-plan.md, and ends with the Co-Authored-By line. Nothing is pushed.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| transcript log -> terminal | Bash commands recorded in the logs are untrusted text and are printed in the restore plan's note column |
| transcript log -> JSON stdout | the same commands go out in the plan JSON's reason field |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261216-cij-01 | Tampering | restore plan note column (_print_plan) | medium | mitigate | The cut path goes through cmd_view(full=False), which cleans before cutting, so a cut never splits or brings back a raw control byte. The full (-v) path still goes through _e (escape + clean) in _print_plan, as today. No new raw-output path is added. |
| T-261216-cij-02 | Information disclosure | test fixtures | low | mitigate | Tests use only the synthetic sed command and the FakeEngine, never real logs. UNRM_CLAUDE_DIR points at tmp_path via the env fixture. |
| T-261216-cij-03 | Tampering | plan JSON reason | low | accept | Unchanged from today: the whole command was already in the JSON reason, and _emit_json \u-escapes non-ASCII and control characters. |
| T-261216-cij-SC | Tampering | npm/pip/cargo installs | high | accept | No package installs in this plan (Typer is already a dependency). Nothing to gate. |
</threat_model>

<verification>
- `uv run pytest -q tests/cli/test_commands.py -k "restore_plan_shortens_stale_command_unless_verbose or restore_usage_says_path"` is green, and both tests were seen red before their GREEN step.
- `uv run unrm restore --help` usage line reads `... [OPTIONS] PATH...`.
- `uv run unrm --claude-dir tests/fixtures restore` still exits 2.
- The four gates pass: uv run pytest -q; uv run ruff check .; uv run ruff format --check .; uv run mypy src.
</verification>

<success_criteria>
- The restore plan note shows a 60-character cut stale command without -v and the whole command with -v, for both the stale note and the --at note. JSON keeps the whole command.
- Restore usage reads PATH..., and a bare restore keeps exit 2 (plain and JSON).
- One commit, nothing pushed, the Follow-ups list has the two new lines.
</success_criteria>

<output>
Create `.planning/quick/261216-cij-a-s-findings-a-and-c-the-restore-plan-s-note-column-prints-t/261216-cij-SUMMARY.md` when done. Include the red assertions seen, the commit hash, and the touched files.
</output>

## Coordinator addendum (user decision 2026-12-16)

The user chose to keep the usage error for a bare `unrm restore` with no paths: do NOT make it restore everything. In Task 2, also make that error say what to type. When no path and no --glob is given, exit 2 (USAGE) with "restore needs a PATH or --glob, e.g. unrm restore src/app.py". In --json mode it goes to stdout as JSON with error and code. Add one assertion for it to test_restore_usage_says_path. If --glob already makes PATH optional, keep that behaviour unchanged.
