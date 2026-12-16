---
phase: quick-261215-vtx
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - src/unrm/cli/text.py
  - src/unrm/cli/commands.py
  - tests/cli/test_commands.py
autonomous: true
requirements:
  - fix-plan-18
  - fix-plan-19
  - fix-plan-20

estimate:
  tokens: 40000
  raw_tokens: 40000
  tasks: 3
  confidence: low

must_haves:
  truths:
    - "In `unrm missing` (removed column) and in `unrm show <file>` (removed line, stale line, timeline note), a Bash command is shown as at most 60 visible characters: its first non-blank line, cleaned with text.clean, then cut to 59 characters plus `…` when it is longer than 60 characters or has more lines. At HEAD 995e459 a 307-character command is printed in full."
    - "With the existing global flag (`unrm -v missing`, `unrm -v show <file>`), the full command is shown, cleaned. `--json` always carries the raw full command in removed_by.command, stale_by.command and timeline[].command, the same as today."
    - "No raw control or format character from a command reaches the terminal, whether it is cut or full. Cutting happens after cleaning, so an escape counts toward the 60 characters and can never be split back into a raw byte. Rich escaping still runs over the whole composed string. test_terminal_output_has_no_control_chars stays green."
    - "`unrm list --restorable`, `unrm missing --restorable` and `unrm deleted --restorable` leave out every record whose best is None (the `—` rows), in both table and JSON output."
    - "Table output of list, missing and deleted prints its own stderr line `N not rebuildable (--restorable hides them)`, or `N not rebuildable (hidden by --restorable)` when the flag is on. N is counted from the records the other filters selected. No such line is printed when N is 0, so the `N file(s); times are local (...)` line in the README is unchanged."
    - "`unrm show <moved file>` prints `moved to <dest>` (escaped) on its own line straight after the `removed by ...` line, and that removed line no longer repeats `→ dest`. `unrm missing` keeps `→ dest` in its removed column."
    - "TUI and restore output are byte-for-byte unchanged: text.what and text.stale_note keep full text by default. Full pytest, ruff check, ruff format --check and mypy src all pass, and exactly one commit holds the three files."
  artifacts:
    - path: src/unrm/cli/text.py
      provides: "CMD_WIDTH = 60; cmd_view(cmd: str, full: bool = True) -> str; what(v, full=True); stale_note(rec, full=True)"
    - path: src/unrm/cli/commands.py
      provides: "RestorableOpt shared option on list_cmd and missing_cmd (and through it the deleted alias); _list(..., restorable=False) counts best-None records, then filters; _print_files prints the count line; _removed_text(rec, full, dest=True); show_cmd uses full = c.verbose > 0, prints `moved to`, shortens the stale line and timeline notes; new -v help text"
    - path: tests/cli/test_commands.py
      provides: "test_cmd_view_cuts_after_cleaning, test_long_command_shortened_unless_verbose, test_restorable_filter_and_count, test_show_says_where_a_moved_file_went"
  key_links:
    - from: src/unrm/cli/text.py
      to: src/unrm/cli/commands.py
      via: "cmd_view / what(v, full) / stale_note(rec, full) are called from _removed_text, show_cmd's stale line and show_cmd's timeline note, with full = c.verbose > 0"
    - from: src/unrm/cli/commands.py
      to: src/unrm/cli/commands.py
      via: "root() puts -v/--verbose into Ctx.verbose; _print_files and show_cmd read c.verbose to decide between cut and full commands"
    - from: src/unrm/cli/commands.py
      to: src/unrm/tui/app.py
      via: "the TUI calls stale_note(r) with no second argument, so the full=True default keeps the TUI unchanged; restore_cmd and _at_notes likewise call stale_note/what with defaults"
---

<objective>
Fix-plan items 18, 19 and 20 (Phase 4, output; sources: field-test.md bugs #3, #4 and #6, listed in fix-plan.md as FT#3-5). All three changes stay in src/unrm/cli plus its tests. Test first.

1. (18, FT#3) The removing command is printed in full: in the `missing` removed column, in the `show` header and in show's timeline notes. On real logs the median is 828 characters and the longest about 9.8k. Shorten it to 60 visible characters with `…`. Print it in full with `-v` and in `--json`.
2. (19, FT#4) On real logs 59% of missing files (332 of 562) have nothing to rebuild (best `—`), and there is no way to hide them. Add `--restorable` to `list` and `missing` (and so to `deleted`), and print a count line whose number is counted, not hardcoded.
3. (20, FT#6) For a moved file, `show` buries `→ <dest>` after the command (after an 828-character command in the field test), so the user never sees where the file went. Print `moved to <path>` on its own line. FileRecord.moved_to is already set by the engine and is already in the JSON.

Reproduced at HEAD 995e459 on a synthetic tests/fixturegen.py tree, built in the planner's scratchpad only. A `rm a.py && python3 - <<'EOF' ... EOF` command (60 filler lines) fills two folded 1000-column rows in `missing`, and four lines in `show` (header plus timeline). `show b.py` after `mv b.py moved_x.py` shows the destination only at the end of the removed line. `unrm missing --restorable` gives "No such option" (exit 2). `-v` exists only as a global option placed before the subcommand. `unrm missing -v` is a usage error today.

Planning prototype: exactly this plan, applied to a scratch copy of src and tests outside the repo. The four new tests fail at HEAD (ImportError for cmd_view, the full command printed, no such option --restorable, no `moved to` line) and pass with the change. Full suite 476 passed (472 at HEAD plus 4). ruff check, ruff format --check and mypy src are clean.

Decisions (Claude's discretion; this quick task has no CONTEXT.md):
- `-v`: reuse the existing global `-v/--verbose` (Ctx.verbose, already documented in design.md §CLI as global). Do not add a per-command `-v`. Its help text becomes "Show full commands and skip/unknown counts (repeatable)." so users can find it.
- Width: 60 visible characters including the `…`, measured after cleaning. A multi-line command always shows its first non-blank line plus `…`, even when that line is short.
- "Restorable" means FileRecord.best is not None (exact or partial). That is exactly the set of rows whose best column is `—`. Partial files stay listed: they are rebuildable, and restore handles them with --yes-partial.
- The count goes on its own stderr line, not appended to the `N file(s); times are local (...)` line. Appending it pushed that line past 80 columns, and the stderr console wrapped it mid-sentence (seen in the prototype).
- Restore output (table notes and the JSON `reason`) and the TUI keep the full command. FT#3 names only `missing` and `show`, and the restore JSON `reason` should stay complete.

Purpose: `missing` and `show` stay readable on real logs, users can hide the noise rows, and a moved file says where it went.
Output: the three files above, in one commit.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@/Users/keelthebananapeel/unrm/CLAUDE.md
@/Users/keelthebananapeel/unrm/src/unrm/cli/text.py
@/Users/keelthebananapeel/unrm/src/unrm/cli/commands.py
@/Users/keelthebananapeel/unrm/tests/cli/test_commands.py
@/Users/keelthebananapeel/unrm/tests/cli/fakes.py

Ground rules for the executor (CLAUDE.md, non-negotiable):
- Never read, write or touch anything under ~/.claude. CLI tests use the `env` fixture: a FakeEngine over a tmp claude dir, set with UNRM_CLAUDE_DIR.
- Use synthetic data only. Never put real transcript content or commands in tests. No network. Install nothing. Do not push.
- Do not edit docs/review/fix-plan.md, PROGRESS.md, README.md, docs/design.md, or any .planning STATE/ROADMAP/BATCH file. The batch orchestrator does the docs.

Batch ordering: other items in this batch also edit src/unrm/cli/commands.py and tests/cli/test_commands.py. vtv (path matching, `_keys`, `_matches`, `--project`) and vtw (disk match and stale display, possibly the status/best column in `_print_files` and `best_label`) land BEFORE this plan. vty (JSON errors, `--version`, messages, help width) lands AFTER it. Run every command from the repository root of the working tree you are executing in. Find code by its content, not by line numbers. The line numbers below are from HEAD 995e459. Keep your edits to these three features. If vtw changed a line you also touch (for example the row list in `_print_files`), keep its change and add yours.

Current code you will change (HEAD 995e459):
- text.py: `what(v: Version) -> str` (~line 53) returns the command in backticks, or the source name when there is no command. `stale_note(rec)` (~71) returns "older than last change ({what(s)} at {local_ts(s.ts)})". `clean(s)` (~29) is the one-line display form: hidden characters become `\xNN`/`\uNNNN` escapes, newline included (it becomes `\x0a`). `clean` is idempotent. The TUI imports `stale_note` and `best_label` from this module (src/unrm/tui/app.py:380 calls `stale_note(r)`).
- commands.py:
  - imports from unrm.cli.text (~26-36);
  - `_e(s)` = escape(clean(str(s))) (~156);
  - `_removed_text(rec)` (~211): "removed by {what(v)}{dest} in session {sess} at {_short(v.ts)}", where dest = " → {rec.moved_to}";
  - `_select(index, missing, glob)` (~242);
  - `_print_files(c, recs, removed)` (~249): "no files match" on stderr when empty; otherwise a table, then `c.err.print(f"{len(recs)} file(s); {tz_label()}")`; the removed column calls `_e(_removed_text(r) or "")`;
  - option aliases JsonOpt/ProjectOpt/SinceOpt/BeforeOpt/GlobOpt (~276-284), and the `_flag(name, help)` helper;
  - `_list(ctx, missing, glob, project, since, before, as_json, removed)` (~291);
  - `list_cmd` (~319) and `missing_cmd` (~333), with `app.command("deleted", ...)(missing_cmd)` as the alias;
  - in `show_cmd` (~386), the text part starts after the JSON early return (~433): header, `if rec.removed_by: c.out.print(_e(_removed_text(rec) or ""))`, `if rec.stale_by: ... stale_note(rec) ...`, then the timeline loop with `note = "; ".join(x for x in (v.note or v.command, *warning_notes(v)) if x)`;
  - `root()` (~788) declares `-v/--verbose` (count=True) with help "Show skip/unknown counts (repeatable)." and stores it in Ctx.verbose;
  - `_list` is also called from root() for bare `unrm` without a terminal, with removed=False as a keyword.
- Callers that must NOT change behavior: restore_cmd calls `stale_note(r)` (~614), `_at_notes` calls `what(unk)` (~546), and the TUI calls `stale_note(r)`. They keep the full text through the full=True defaults.
- Console widths: c.out is 1000 columns when stdout is not a TTY (CliRunner), and c.err uses Rich's default of 80. Keep every new stderr line well under 80 columns.
- Tests: tests/cli/test_commands.py uses `run(*args)` (CliRunner on app), `js(result)` (json.loads of stdout), and the `env` fixture returning (work, eng), where eng.index.files is a mutable dict. From .fakes it uses `ver(path, content, *, quality, source, minutes, command)`, which sets session "abcdef12-0000" and ts T0 2026-12-01T12:00Z + minutes. It also uses `record(path, versions, disk=DiskStatus.MISSING)`, which computes best and sets removed_by to the last BASH_RM version but never sets moved_to or stale_by, so a test sets those itself. `_plain(text)` strips ANSI from help output. sample_index has /proj/src/gone.py, /proj/src/removed.txt (rm -rf src/), /proj/big.txt (partial), all MISSING with a best; /proj/README.md (MATCH); /proj/odd.sh (CHANGED, UNKNOWN only, best None). Existing tests that must stay green as they are: test_moved_to_shown (asserts "`mv a b` → /proj/b.txt" in `missing`), test_terminal_output_has_no_control_chars, test_empty_list_says_so, test_stale_exact_marked_everywhere (restore reason starts "older than last change (`sed -i s/a/b/ s.txt` at "), test_verbose_prints_skip_counts.
</context>

<tasks>

<task type="tracer" tdd="true">
  <name>Task 1: Commands shortened to 60 characters in missing and show, full with -v and in JSON (fix-plan 18), RED then GREEN</name>
  <files>tests/cli/test_commands.py, src/unrm/cli/text.py, src/unrm/cli/commands.py</files>
  <read_first>src/unrm/cli/text.py (clean, what, stale_note), src/unrm/cli/commands.py (imports, _e, _removed_text, _print_files, show_cmd text part, root -v option), tests/cli/test_commands.py (run, js, env, _plain, _stale, test_moved_to_shown, EVIL / test_terminal_output_has_no_control_chars), tests/cli/fakes.py (ver, record)</read_first>
  <behavior>
    - New section banner at the end of tests/cli/test_commands.py: `# --- fix-plan 18-20: list / missing / show output (FT#3, FT#4, FT#6)` padded with dashes in the file's banner style.
    - test_cmd_view_cuts_after_cleaning(): import cmd_view inside the test body, so that at HEAD only this test fails, not the whole module. With long = "rm -rf " + 300 × "d": cmd_view(long) == long (the default is full); cmd_view(long, full=False) == long[:59] + "…". cmd_view("ls -la", full=False) == "ls -la". cmd_view(60 × "x", full=False) == 60 × "x" (exactly 60 is not cut). cmd_view("python3 - <<'EOF'\nprint(1)\nEOF", full=False) == "python3 - <<'EOF'…". cmd_view("\n  ls\r\nmore", full=False) == "ls…" (leading blank lines are skipped, CRLF counts as a line break). e = cmd_view(20 × "\x1b", full=False): e == 14 × "\\x1b" + "\\x1" + "…", len(e) == 60, and no raw ESC in e. That proves the cut happens after cleaning: 20 raw characters become 80 once escaped.
    - test_long_command_shortened_unless_verbose(env): add three records to eng.index.files. p="/proj/long.txt": [ver(p, b"x\n"), ver(p, None, quality=ABSENT, source=BASH_RM, minutes=1, command=cmd)] with cmd = "\x1b[2Jrm -rf " + 300 × "d". Its cleaned form is vis = "\\x1b[2Jrm -rf " + 300 × "d". p2="/proj/script.txt": the same shape with cmd2 = "python3 - <<'EOF'\n" + 30 × "import os\n" + "EOF". p3="/proj/st.txt": [ver(p3, b"x\n"), sed], where sed = ver(p3, None, quality=UNKNOWN, source=BASH_UNTRACKED, minutes=1, command=cmd3), cmd3 = "sed -i " + 50 × "s/a/b/;" + " st.txt", and rec.stale_by = sed. Assertions:
      (a) run("missing").stdout contains "`" + vis[:59] + "…`" and "`python3 - <<'EOF'…`", and contains neither 60 × "d" nor "import os".
      (b) run("show", p).stdout contains vis[:59] + "…" exactly twice (removed line and timeline note) and no 60 × "d".
      (c) run("show", p3).stdout contains "stale:", contains cmd3[:59] + "…" exactly twice (stale line and timeline note), and does not contain cmd3.
      (d) For args in ("missing",) and ("show", p): run("-v", *args).stdout contains vis and no raw "\x1b". run("-v", "missing").stdout contains "\\x0aimport os". run("-v", "show", p3).stdout contains cmd3.
      (e) The JSON keeps the raw full text: missing --json removed_by.command == cmd for p and == cmd2 for p2; show p --json timeline[-1].command == cmd; show p3 --json stale_by.command == cmd3.
      (f) "Show full commands" is in _plain(run("--help").stdout).
      Lengths are chosen so a full command plus its row stays under the 1000-column CliRunner width, so nothing folds.
    - At HEAD both tests fail: the first with ImportError, the second on (a), because the full command is printed.
  </behavior>
  <action>
RED: add the section banner and the two tests above. Run them and confirm both fail for the stated reasons, and that every other test still passes. Do not commit.

GREEN, in src/unrm/cli/text.py (per fix-plan 18):
- Add the module constant CMD_WIDTH = 60, with a one-line comment giving the why (FT#3: real removing commands have a median of 828 characters).
- Add cmd_view(cmd: str, full: bool = True) -> str. When full, return cmd unchanged; callers already clean it through _e. Otherwise: take cmd.strip().splitlines() (an empty list becomes a single empty line) and clean the first line with clean(). If there was exactly one line and the cleaned text is at most CMD_WIDTH characters, return it. Otherwise return its first CMD_WIDTH - 1 characters plus "…" (U+2026). Its docstring says why the cut comes after cleaning: escapes count toward the width, and a cut can only split printable escape text, never produce a raw control byte.
- Change what(v) to what(v: Version, full: bool = True), so it puts cmd_view(v.command, full) in the backticks. Change stale_note(rec) to stale_note(rec: FileRecord, full: bool = True), so it passes full to what. The defaults keep the TUI, restore_cmd and _at_notes unchanged. Do not touch those callers.

GREEN, in src/unrm/cli/commands.py:
- Import cmd_view from unrm.cli.text (keep the list sorted).
- Change _removed_text to _removed_text(rec: FileRecord, full: bool, dest: bool = True) -> str | None. It calls what(v, full), and appends " → {rec.moved_to}" only when dest is true and moved_to is set. Rename the local so it does not shadow the dest parameter. The dest parameter is used by Task 3; with its default, the missing column behaves as today.
- In _print_files, the removed column calls _removed_text(r, c.verbose > 0).
- In show_cmd's text part, after the JSON early return, set full = c.verbose > 0 once:
  - the removed line calls _removed_text(rec, full) (Task 3 adds dest=False here);
  - the stale line uses stale_note(rec, full); if the f-string gets too long for ruff's line limit, pull it into a local;
  - in the timeline loop the note uses v.note or (v.command and cmd_view(v.command, full)), instead of v.note or v.command.
- In root(), change the -v/--verbose help to "Show full commands and skip/unknown counts (repeatable)." Change nothing else about the option: it stays global, before the subcommand.
- Leave _file_json, show's JSON rows, restore_cmd, _at_notes and src/unrm/tui untouched. JSON already carries the raw command.
  </action>
  <verify>
    <automated>uv run pytest -q tests/cli/test_commands.py -k "cmd_view_cuts_after_cleaning or long_command_shortened_unless_verbose or terminal_output_has_no_control_chars or moved_to_shown or stale_exact_marked_everywhere or verbose_prints_skip_counts or show_escapes"</automated>
  </verify>
  <done>Both new tests pass. The existing terminal-safety, moved_to, stale and verbose tests are still green. `uv run pytest -q tests/cli` passes. No commit yet.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 2: --restorable on list/missing/deleted plus a counted "not rebuildable" line (fix-plan 19), RED then GREEN</name>
  <files>tests/cli/test_commands.py, src/unrm/cli/commands.py</files>
  <read_first>src/unrm/cli/commands.py (GlobOpt and the option aliases, _flag, _select, _list, _print_files, list_cmd, missing_cmd, the deleted alias, root's bare-unrm _list call), tests/cli/test_commands.py (test_list_filters, test_missing_and_alias, test_empty_list_says_so)</read_first>
  <behavior>
    - test_restorable_filter_and_count(env):
      (a) Before adding anything, "not rebuildable" is not in run("missing").stderr: every missing file in sample_index has a best, so no line is printed when the count is 0.
      (b) Add two MISSING records with nothing to rebuild: for p in ("/proj/pic.png", "/proj/copied.bin"), record(p, [ver(p, None, quality=UNKNOWN, source=BASH_CP)]).
      (c) files = missing --json files; nb = the number of files whose best is None. Assert nb == 2.
      (d) r = run("missing"): r.stderr contains f"{len(files)} file(s); times are local" and f"\n{nb} not rebuildable (--restorable hides them)\n", and "/proj/pic.png" is in r.stdout.
      (e) r = run("missing", "--restorable"): exit code 0; neither "/proj/pic.png" nor "/proj/copied.bin" is in stdout; stderr contains f"{len(files) - nb} file(s); times are local" and f"{nb} not rebuildable (hidden by --restorable)".
      (f) kept = missing --restorable --json files: len(kept) == len(files) - nb and every kept best is truthy. js(run("deleted", "--restorable", "--json")) == {"files": kept}.
      (g) listed = list --json files; nb_all is counted from it (3 at HEAD: odd.sh plus the two new records). f"{nb_all} not rebuildable (" is in run("list").stderr. list --restorable --json has len(listed) - nb_all files, all with a truthy best.
      (h) Delete every record whose best is not None from eng.index.files. Then r = run("missing", "--restorable") gives exit code 1, and r.stderr contains "no files match" and "2 not rebuildable (hidden by --restorable)". Use substring checks, not equality, because vty may reword messages later.
    - At HEAD the test fails at (e): "No such option: --restorable", exit 2.
  </behavior>
  <action>
RED: add the test above under the Task 1 banner. Run it and confirm it fails at the --restorable call. Do not commit.

GREEN, in src/unrm/cli/commands.py (per fix-plan 19):
- Next to GlobOpt, add the shared alias RestorableOpt: Annotated[bool, typer.Option("--restorable", metavar="", help="Hide files with nothing to rebuild (best —).")]. metavar="" matches the other flags, which hide the bool metavar.
- Add a parameter restorable: RestorableOpt = False to list_cmd and to missing_cmd, before as_json. The deleted alias reuses missing_cmd, so it gets the flag automatically.
- Give _list a trailing parameter restorable: bool = False, so root()'s bare-unrm call stays as it is. After recs = _select(...), count nb = the records whose best is None, then keep only the records with a best if restorable is set. JSON output emits the filtered list. Table output calls _print_files(c, recs, removed, nb, restorable). Keep the empty-result NOTHING exit as it is: it now applies to the filtered list. Update list_cmd and missing_cmd to pass restorable through.
- Extend _print_files to _print_files(c, recs, removed, not_rebuildable: int = 0, hidden: bool = False). Build the count line once: f"{not_rebuildable} not rebuildable (hidden by --restorable)" when hidden, f"{not_rebuildable} not rebuildable (--restorable hides them)" otherwise, and no line when the count is 0. When recs is empty, print "no files match" and then the count line (if any) on c.err, then return. Otherwise keep the table and the existing f"{len(recs)} file(s); {tz_label()}" line unchanged, then print the count line (if any) on c.err as its own line. The count must come from the records, never a constant.
  </action>
  <verify>
    <automated>uv run pytest -q tests/cli/test_commands.py -k "restorable_filter_and_count or list_filters or missing_and_alias or empty_list_says_so or no_args_not_tty_runs_list or list_json_keys"</automated>
  </verify>
  <done>The new test passes. The existing list/missing/empty/bare-unrm tests are still green. `unrm missing --help` lists --restorable. No commit yet.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 3: show prints "moved to <path>" (fix-plan 20), RED then GREEN, then full gates and the single commit</name>
  <files>tests/cli/test_commands.py, src/unrm/cli/commands.py</files>
  <read_first>src/unrm/cli/commands.py (_removed_text after Task 1, the show_cmd removed line), tests/cli/test_commands.py (test_moved_to_shown)</read_first>
  <behavior>
    - test_show_says_where_a_moved_file_went(env): for (path, dest) in (("/proj/a.txt", "/proj/b.txt"), ("/proj/c.txt", "/proj/\x1b[31mred.txt")), build mv = ver(path, None, quality=ABSENT, source=BASH_MV, minutes=1, command="mv x y") and rec = record(path, [ver(path, b"a"), mv]), set rec.removed_by, rec.moved_to = mv, dest, and store it in eng.index.files.
      (a) run("show", "/proj/a.txt").stdout contains "moved to /proj/b.txt", contains "/proj/b.txt" exactly once (no `→` repeat on the removed line), and contains "removed by `mv x y` in session".
      (b) js(run("show", "/proj/a.txt", "--json"))["moved_to"] == "/proj/b.txt".
      (c) run("show", "/proj/c.txt").stdout contains "moved to /proj/\\x1b[31mred.txt" and no raw "\x1b". The destination comes from a log and is untrusted.
    - At HEAD the test fails at (a): there is no "moved to" line, and the destination appears only after `→`.
  </behavior>
  <action>
RED: add the test above under the same banner. Run it and confirm it fails at (a).

GREEN, in show_cmd (per fix-plan 20):
- The removed line calls _removed_text(rec, full, dest=False).
- Inside the same if rec.removed_by: block, add: if rec.moved_to, print f"moved to {_e(rec.moved_to)}" on c.out. The engine sets moved_to only together with removed_by. Leave the missing column on the default dest=True, so test_moved_to_shown keeps passing with "`mv a b` → /proj/b.txt".

Then run all gates from the repository root:
- uv run pytest -q
- uv run ruff check .
- uv run ruff format --check .
- uv run mypy src

If ruff format would reflow a new test line, run `uv run ruff format tests/cli/test_commands.py src/unrm/cli` and re-run the gates. Use `# fmt: skip` only for the multi-argument ver(...) calls the existing tests already handle that way.

Then make exactly ONE commit containing only src/unrm/cli/text.py, src/unrm/cli/commands.py and tests/cli/test_commands.py. Suggested subject: "fix(cli): short commands, --restorable, show moved to (fix-plan 18-20)". Do not commit after Task 1 or Task 2.
  </action>
  <verify>
    <automated>uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy src</automated>
  </verify>
  <done>All four new tests pass, and the full suite passes with 4 more tests than before this plan (472 at HEAD 995e459, before vtv/vtw add theirs), 0 failed. ruff, format and mypy are clean. `git show --stat --format= HEAD` lists exactly the three files.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| transcript JSONL -> CLI text output | Bash command text (Version.command) and moved_to paths come from logs. They can hold ESC/OSC sequences, C1, bidi, zero-width and line/paragraph separators, and Rich markup. All of it is untrusted and is printed to the user's terminal. |
| CLI flags -> list/missing filtering | --restorable and -v only choose what to show. No path or write is involved. |

## STRIDE Threat Register

ASVS L1, V5 output encoding: escape everything printed to a terminal that comes from a log.

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261215-vtx-01 | Tampering (terminal escape injection) | text.cmd_view, and _removed_text / show_cmd's stale line and timeline note | medium | mitigate | cmd_view cleans first, then cuts, so a cut can only split printable escape text (`\x1`), never bring back a raw byte. Full mode returns the raw text, which every caller passes through _e() (clean + Rich escape) as part of the composed string. Tests: test_cmd_view_cuts_after_cleaning (20 ESC give exactly 60 characters with no raw ESC), test_long_command_shortened_unless_verbose (ESC in a long command, cut and with -v), and the existing test_terminal_output_has_no_control_chars |
| T-261215-vtx-02 | Tampering (terminal escape injection) | show_cmd `moved to` line | medium | mitigate | moved_to is printed only through _e(). test_show_says_where_a_moved_file_went uses a destination holding `\x1b[31m` and asserts the escaped form with no raw ESC |
| T-261215-vtx-03 | Tampering (Rich markup injection) | cut command inside a markup-rendered line | low | mitigate | Rich escape() runs over the whole composed string after the cut, and the cut text always ends in `…`, never in a lone backslash. The existing EVIL `[bold]markup[/bold]` case stays green |
| T-261215-vtx-04 | Repudiation / misleading output | a cut command hides what else a compound command did; --restorable hides rows | low | mitigate | Every cut ends in `…`. -v and --json carry the full text, and the -v help says so. When --restorable hides rows, a stderr line says how many: "N not rebuildable (hidden by --restorable)" |
| T-261215-vtx-05 | Denial of service | cmd_view on a ~9.8k-character command | low | accept | strip + splitlines + clean of the first line are linear in the command length, once per printed row |
| T-261215-vtx-SC | Tampering | npm/pip/cargo installs | high | accept | No installs in this plan. Only the stdlib and the existing typer/rich are used. No package-legitimacy gate needed |
</threat_model>

<verification>
- New tests [HEAD=0 EXPECT==4]: `grep -cE 'def test_(cmd_view_cuts_after_cleaning|long_command_shortened_unless_verbose|restorable_filter_and_count|show_says_where_a_moved_file_went)' tests/cli/test_commands.py`. At HEAD, running them would give 4 failed (measured in the planning prototype); after this plan, 4 passed.
- `grep -v '^#' src/unrm/cli/text.py | grep -c 'def cmd_view'` [HEAD=0 EXPECT==1]
- `grep -c 'CMD_WIDTH = 60' src/unrm/cli/text.py` [HEAD=0 EXPECT==1]
- `grep -v '^#' src/unrm/cli/commands.py | grep -c '"--restorable"'` [HEAD=0 EXPECT==1] (one shared RestorableOpt alias)
- `grep -v '^#' src/unrm/cli/commands.py | grep -c 'not rebuildable'` [HEAD=0 EXPECT==1]
- `grep -v '^#' src/unrm/cli/commands.py | grep -c 'moved to '` [HEAD=0 EXPECT==1]
- `grep -c 'Show full commands' src/unrm/cli/commands.py` [HEAD=0 EXPECT==1]
- TUI unchanged (guard): `git show --stat --format= HEAD -- src/unrm/tui src/unrm/engine | wc -l` after the commit [EXPECT==0]
- `uv run pytest -q` [HEAD 995e459: 472 passed; EXPECT: previous count + 4, 0 failed]. The prototype on HEAD gave 476 passed in about 25 s.
- `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy src` are clean.
- Optional manual check on a synthetic tree only (never `--claude-dir ~/.claude`): build a tests/fixturegen.py Tree in a tmp folder with a long multi-line `rm` command and an `mv`, then run `uv run unrm --claude-dir <tmp>/.claude missing` and `show <moved file>`.
</verification>

<success_criteria>
- `missing` and `show` print each command in at most 60 visible characters with `…`. `unrm -v ...` and `--json` give the full command. No raw control character reaches the terminal.
- `list --restorable`, `missing --restorable` and `deleted --restorable` drop the `—` rows. Table output prints a counted "N not rebuildable (...)" line when N > 0.
- `show` prints `moved to <path>` for a moved file.
- TUI and restore output are unchanged. One atomic commit holds three files. All gates are green.
- Skipped, by design: a per-command `-v` (the global one is reused), shortening in restore notes and in the TUI, and the docs (README label table, design.md CLI spec), which belong to fix-plan Phase 5.
</success_criteria>

<output>
Create `.planning/quick/261215-vtx-fix-plan-items-18-20-list-missing-show-output/261215-vtx-SUMMARY.md` when done
</output>
