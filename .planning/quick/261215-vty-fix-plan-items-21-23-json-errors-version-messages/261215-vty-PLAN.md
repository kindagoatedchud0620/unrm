---
phase: quick-261215-vty
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - tests/cli/test_commands.py
  - tests/cli/test_safety.py
  - src/unrm/cli/commands.py
  - src/unrm/cli/safety.py
  - docs/review/red-team.md
autonomous: true
requirements:
  - SE#9
  - FT#8
  - FT#12
  - FT#13
  - RT-38

estimate:
  tokens: 70000
  raw_tokens: 70000
  tasks: 3
  confidence: low   # no calibration run (the brief says no GSD commands), so factor 1.0 and zero samples

must_haves:
  truths:
    - "With JSON output on (global `--json`, or the command's own `--json` once the command body runs), every fatal error writes exactly one JSON object `{\"error\": str, \"code\": int}` to stdout and nothing to stderr. The exit code is the same as today. An ambiguous path adds `\"details\": [candidate paths]`"
    - "Covered paths: claude dir not found (2); bad --since/--before/--at (2); --in-place without --project, --in-place with --to (2); no match / ambiguous in show and restore (1); nothing matched under --project (1); --force without a terminal (3); output folders already exist (3); and Click usage errors while parsing a subcommand when the global --json was given (missing argument, unknown option, option without its value: 2)"
    - "Text mode is unchanged except the fixed strings: errors still go to stderr with the `unrm: ` prefix, and Typer's usage box still shows for usage errors"
    - "`unrm --version` prints `unrm <version>` from importlib.metadata and exits 0 before anything else runs (even with a missing --claude-dir)"
    - "A regular file where a folder is needed gives target = the would-be file and reason `a file is in the way at <blocking path>` (action and exit code unchanged). A restore that writes nothing prints `nothing written (<reason>)` when all items share one reason, for example `nothing written (output folder is inside the claude dir)`, and never `wrote 0 file(s) to ...`"
    - "The help epilogs reflow to the terminal width at 60, 80 and 120 columns with no orphan words. Piped stderr is not folded at 80 columns"
  artifacts:
    - path: src/unrm/cli/commands.py
      provides: "_fail(c, code, msg, details=None) -> NoReturn; _get(ctx, as_json=False); class _JsonErrors(TyperGroup) with invoke(); app = typer.Typer(cls=_JsonErrors, ...); _version eager callback + --version on root; _no_match(arg) -> str; _ambiguous -> NoReturn; one-line-per-paragraph EPILOG and RESTORE_EPILOG; nothing-written summary in _print_plan; err Console width rule"
    - path: src/unrm/cli/safety.py
      provides: "_in_the_way(root, original) -> tuple[Path, Path] | None, used by plan_restore when safe_target refuses (restore-folder mode only)"
    - path: tests/cli/test_commands.py
      provides: "test_json_errors_on_stdout (18 cases), test_json_error_escapes_hostile_path, test_json_ambiguous_lists_candidates, test_version, test_error_hint_not_folded, test_restore_inside_claude_dir_says_nothing_written, test_restore_exists_only_says_nothing_written, test_help_epilog_wraps_greedily (6 cases)"
    - path: tests/cli/test_safety.py
      provides: "test_file_in_the_way_reports_blocker"
    - path: docs/review/red-team.md
      provides: "RT-38 ticked, with a one-line status"
  key_links:
    - from: src/unrm/cli/commands.py
      to: src/unrm/cli/commands.py
      via: "_JsonErrors.invoke catches typer.TyperException -> ctx.find_object(Ctx).json -> _emit_json(c, {error, code}) -> typer.Exit(e.exit_code)"
    - from: src/unrm/cli/commands.py
      to: src/unrm/cli/commands.py
      via: "each command calls _get(ctx, as_json), which sets Ctx.json, so _fail and _JsonErrors see the per-command --json too"
    - from: src/unrm/cli/commands.py
      to: src/unrm/cli/safety.py
      via: "restore_cmd -> safety.plan_restore -> _in_the_way -> PlannedWrite(target, SKIP_UNSAFE, reason) -> _print_plan / _plan_json"
---

<objective>
Fix-plan items 21, 22 and 23 (sources SE#9, FT#8, FT#12, FT#13, RT-38), in one commit.

- 21: with `--json`, errors print nothing on stdout. Fix: when JSON output is on, every error path writes `{"error": "...", "code": n}` to stdout. Exit codes stay the same, and the existing `_emit_json` (stdout encoding fallback, `\u` escaping of control and bidi characters) does the writing.
- 22: there is no `--version`. Fix: an eager Typer option on the root callback that reads the version from importlib.metadata.
- 23: misleading restore-plan messages (RT-38) and help text that wraps badly (FT#12, and the 80-column hint fold in FT#8). Fix the strings.

Measured in planning (HEAD 995e459, on a scratch copy under /private/tmp/claude-501/s/966420410422/scratchpad/plan-vty/):
- Typer is 0.29.3 (0.29.1 on Python 3.10, per uv.lock; both cached wheels checked). Typer 0.29 vendors Click as `typer._click`. Its `ClickException` / `UsageError` / `BadParameter` all derive from the public `typer.TyperException`, which has `exit_code` and `format_message()`. `typer.Typer(cls=...)` takes a `TyperGroup` subclass (Context7, Typer docs 0.29.2 reference). The eager version option follows the Typer "Version CLI Option, is_eager" tutorial.
- Help width: setting `context_settings={"max_content_width": N}` does nothing to Typer's Rich help. A test app gave identical output with and without it. `rich_utils` sizes its console from the terminal (or the `TERMINAL_WIDTH` env var, read at import) and prints epilog paragraphs with their hard newlines intact (`_fix_linebreaks` only joins paragraphs). The bad wraps ("write / error", "mirrors each / file's") come from source lines of 79-80 characters inside the 78 usable columns. So the fix is in the strings: each epilog paragraph becomes one logical line and Rich reflows it to any width. No width setting is added. This departs from the brief's "set a help width": the only Typer knobs are an env var or a private module global, and both pin a fixed width, which is worse on narrow terminals. The planner's call, recorded here.
- The prototype in the scratch copy: all 31 new tests (below) fail at HEAD (31 failed, 148 passed in tests/cli) and pass with the change (179 passed). Full suite: 503 passed (472 at HEAD). `ruff check`, `ruff format --check` and `mypy src` are clean.

Feasibility of usage errors raised by Click before the command body runs (the brief asked for a decision):
- Covered: errors raised while parsing a subcommand's arguments when the global `--json` was given (`unrm --json show` with a missing PATH, `unrm --json list --bogus`, `unrm --json show x --at`). The root callback has already run, so Ctx.json is known. These are caught in `_JsonErrors.invoke`. The bare `unrm --json` path (root callback runs `_list`) is covered too.
- Not covered, and left as Typer's stderr usage box with exit 2: (a) root-level parse errors and unknown commands (`unrm --json --bogus`, `unrm --json nosuch`). They are raised before the root callback creates the output console. Covering them means replacing Typer's `_main` error handling. (b) A subcommand parse error when only the subcommand's own `--json` was given (`unrm show --json` with no PATH). Click fails before that option's value is known. An argv sniff for `--json` would misfire when `--json` is the value of another option.
- Not error paths, so unchanged: the restore plan JSON with exit 1/3/4 (items carry `error`/`reason`), `list` printing `{"files": []}` with exit 1, Ctrl-C/EOF aborts, and the non-fatal per-path "no file matches" warnings from a restore where other paths matched. Those warnings stay on stderr because stdout carries the plan.

Purpose: scripts that use `--json` get a parseable error, users can report their version, and restore/help output says what really happened.
Output: changes in commands.py and safety.py, 31 new tests, the RT-38 tick, one atomic commit.

Out of scope (named so the executor does not add them):
- The `<bool>` metavar on Typer's built-in `--help` (FT#12, second half). It comes from Typer's own help option. Removing it means replacing the help option on every command.
- "A file is in the way" detection for `--in-place`. RT-38's case is the restore folder (`--to`/default). In place still says "path is outside --project or not safe to write".
- README, CHANGELOG, docs/design.md, fix-plan.md (the batch orchestrator writes the Done line).
- Any change to exit codes, to `_emit_json`, or to the JSON shape of successful output.

Sequencing: items vtv (matching: `_matches`, `_lookup`, `_no_match` hint), vtw (disk display) and vtx (list/missing/show output, `--restorable`, `-v`) land in src/unrm/cli/commands.py before this one. Find everything by function or constant name, not line numbers. Keep whatever hint text, matching logic or extra parameters those items left. Only change how errors are delivered.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@/Users/keelthebananapeel/unrm/CLAUDE.md
@/Users/keelthebananapeel/unrm/docs/review/red-team.md
@/Users/keelthebananapeel/unrm/docs/review/field-test.md
@/Users/keelthebananapeel/unrm/src/unrm/cli/commands.py
@/Users/keelthebananapeel/unrm/src/unrm/cli/safety.py
@/Users/keelthebananapeel/unrm/tests/cli/test_commands.py

Ground rules for the executor (CLAUDE.md, non-negotiable):
- Never read, write or touch anything under ~/.claude. Tests use the `env` fixture (FakeEngine, tmp_path claude dir) or tmp_path trees only.
- No real transcript content anywhere. No network. Install nothing. Do not push.
- Stage files explicitly and never `git add -A` (.planning/ stays out of the commit).

Current code (HEAD 995e459; siblings may have moved lines, so find these by name):
- commands.py `app = typer.Typer(add_completion=False, no_args_is_help=False, help=..., epilog=EPILOG)`. `Ctx` dataclass (claude_dir, json, verbose, out, err), defined below `app`. `_get(ctx)` returns `ctx.find_object(Ctx)`. `_emit_json(c, data)` writes to `c.out.file`. `_e(s)` = `escape(clean(str(s)))`.
- Error sites today: `_scan` (claude dir not found: stderr print, then Exit with USAGE); `_no_match(c, arg)` prints `unrm: no file in the logs matches X; try: unrm list --glob '*X'`; `_ambiguous(c, arg, recs)` prints `unrm: N files match X; be more specific:` plus up to 20 indented paths; `_find_one` calls one of them, then exits with NOTHING; `_restore_select` exits with NOTHING after `_ambiguous`, and calls `_no_match` for each unmatched path (non-fatal); `restore_cmd` raises `typer.BadParameter` for `--in-place` without `--project` and for `--in-place` with `--to`, prints the `--force` terminal refusal then exits with REFUSED, catches `FileExistsError` from `safety.plan_restore` then exits with REFUSED, and after `_restore_select` returns nothing prints `nothing matches under --project X` (only with --project), then exits with NOTHING. `parse_time` raises `typer.BadParameter`. It is called in `_list`, `show_cmd` and `restore_cmd`, each after `c = _get(ctx)`.
- `_print_plan` non-dry summary: `wrote {n} file(s) to {root}; skipped {k}` plus `; failed {f}`.
- `root(...)` callback builds `out=Console(..., width=None if sys.stdout.isatty() else 1000)` and `err=Console(stderr=True, emoji=False, no_color=..., force_terminal=color)` with no width rule.
- safety.py `plan_restore`: when `safe_target`/`_in_place_target` returns None it calls `skip(Action.SKIP_UNSAFE, f"path is {where}not safe to write")`, and the `skip` helper's target defaults to `root`. `safe_target` refuses a non-directory at any non-final component (and symlinks, `..`, long names, realpath escapes). `_components(original)` splits a log path. `_escape(name)` makes a component portable.
- docs/review/red-team.md line `- [ ] RT-38 [severity: low] Misleading plan output` with two sub-bullets. A fixed item looks like the RT-32 entry: `- [x] ...` plus a `  - Status (fix-plan item N, 2026-12-15): fixed. ...` sub-bullet.

Tests (verified in planning: RED at HEAD, GREEN with the change). Append this block at the end of tests/cli/test_commands.py, and add `from itertools import pairwise` to its imports (ruff isort puts it after `from datetime import ...`). `_plain`, `run`, `js`, `env`, `record`, `ver`, `DiskStatus` and `cli` already exist in that file:

```python
# --- fix-plan 21-23: JSON errors, --version, messages -------------------------


def _gone_twice(eng) -> None:
    eng.index.files["/other/src/gone.py"] = record("/other/src/gone.py", [ver("/x", b"x")])


def _plan_exists(*a, **k):
    raise FileExistsError("output folders already exist: unrm-restored/x[-2..-99]")


_JSON_ERRORS = [
    # (args, exit code, setup)
    (["--json", "--claude-dir", "{nope}", "list"], 2, None),
    (["--json", "--claude-dir", "{nope}"], 2, None),  # bare unrm, not a terminal: lists
    (["--claude-dir", "{nope}", "verify", "--json"], 2, None),
    (["list", "--json", "--since", "garbage"], 2, None),
    (["--json", "show", "nothing-here"], 1, None),
    (["show", "gone.py", "--json"], 1, _gone_twice),
    (["show", "gone.py", "--at", "garbage", "--json"], 2, None),
    (["restore", "/nope/x", "--json"], 1, None),
    (["restore", "/nope/x", "/nope/y", "--json"], 1, None),
    (["restore", "/proj/README.md", "--project", "/proj/src", "--json"], 1, None),
    (["restore", "gone.py", "--dry-run", "--json"], 1, _gone_twice),
    (["restore", "x", "--in-place", "--json"], 2, None),
    (["restore", "x", "--in-place", "--project", "/p", "--to", "o", "--json"], 2, None),
    (["restore", "/proj/src/gone.py", "--force", "--json"], 3, None),
    (["restore", "/proj/src/gone.py", "--json"], 3, "exists"),
    (["restore", "/", "--at", "99999999999d", "--json"], 2, None),
    (["--json", "show"], 2, None),  # Click: missing argument, after the root callback
    (["--json", "list", "--bogus"], 2, None),  # Click: unknown option
]


@pytest.mark.parametrize(("args", "code", "setup"), _JSON_ERRORS)
def test_json_errors_on_stdout(env, monkeypatch, tmp_path, args, code, setup) -> None:
    _, eng = env
    if setup == "exists":
        from unrm.cli import safety

        monkeypatch.setattr(safety, "plan_restore", _plan_exists)
    elif setup:
        setup(eng)
    r = run(*[a.format(nope=tmp_path / "nope") for a in args])
    assert r.exit_code == code, r.output
    d = js(r)
    assert d["code"] == code and isinstance(d["error"], str) and d["error"]
    assert set(d) <= {"error", "code", "details"}
    assert r.stderr == ""


def test_json_error_escapes_hostile_path(env) -> None:
    esc, rlo = chr(0x1B), chr(0x202E)  # terminal escape, bidi override
    arg = f"evil{esc}[2J{rlo}.py"
    r = run("--json", "show", arg)
    assert r.exit_code == 1 and esc not in r.stdout and rlo not in r.stdout
    assert arg in js(r)["error"]  # escaped on the wire, exact after decoding


def test_json_ambiguous_lists_candidates(env) -> None:
    _, eng = env
    _gone_twice(eng)
    d = js(run("--json", "show", "gone.py"))
    assert d["details"] == ["/other/src/gone.py", "/proj/src/gone.py"]


def test_version(tmp_path) -> None:
    import importlib.metadata

    want = f"unrm {importlib.metadata.version('unrm')}"
    r = run("--claude-dir", str(tmp_path / "nope"), "--version", "list")
    assert r.exit_code == 0 and r.stdout.strip() == want
    assert "--version" in _plain(run("--help").stdout)


def test_error_hint_not_folded(env) -> None:
    r = run("show", "a" * 120 + ".py")
    assert r.exit_code == 1 and "a" * 120 in r.stderr  # FT#8: piped stderr is not folded at 80


def test_restore_inside_claude_dir_says_nothing_written(env, monkeypatch) -> None:
    work, _ = env
    claude = work.parent / "claude"
    monkeypatch.chdir(claude)
    r = run("restore", "/proj/src/gone.py")
    assert r.exit_code == 3
    assert r.stdout.strip().splitlines()[-1] == (
        "nothing written (output folder is inside the claude dir)"
    )
    assert not (claude / "unrm-restored").exists()


def test_restore_exists_only_says_nothing_written(env, tmp_path) -> None:
    _, eng = env
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "keep.txt").write_bytes(b"mine")
    p = (proj / "keep.txt").as_posix()
    eng.index.files[p] = record(p, [ver(p, b"theirs")], DiskStatus.CHANGED)
    r = run("restore", p, "--in-place", "--project", str(proj))
    assert r.exit_code == 1
    assert r.stdout.strip().splitlines()[-1] == "nothing written (exists; --force to overwrite)"


def _epilog_lines(out: str, epilog: str) -> list[str]:
    return [line.strip() for line in out[out.index(epilog[:20]) :].splitlines()]


@pytest.mark.parametrize("width", [60, 80, 120])
@pytest.mark.parametrize("args", [["--help"], ["restore", "--help"]])
def test_help_epilog_wraps_greedily(env, monkeypatch, width: int, args: list[str]) -> None:
    """Typer's Rich help keeps hard newlines, so a paragraph must reflow on its own (FT#12)."""
    monkeypatch.setenv("COLUMNS", str(width))
    epilog = cli.RESTORE_EPILOG if args[0] == "restore" else cli.EPILOG
    lines = _epilog_lines(_plain(run(*args).stdout), epilog)
    for cur, nxt in pairwise(lines):
        if cur and nxt:  # a break inside a paragraph only where the next word did not fit
            assert len(cur) + 1 + len(nxt.split()[0]) > width - 2, (cur, nxt)
    assert all("\n" not in p for p in cli.EPILOG.split("\n\n") + cli.RESTORE_EPILOG.split("\n\n"))
```

Append this at the end of tests/cli/test_safety.py (`plan_restore`, `apply_plan`, `Action`, `ver`, `yes` and `Path` are already imported or defined there):

```python
def test_file_in_the_way_reports_blocker(tmp_path: Path) -> None:
    """RT-38: name the file that blocks a needed folder, and the real target."""
    root = tmp_path / "out"
    (root / "proj").mkdir(parents=True)
    (root / "proj" / "sub").write_bytes(b"x")
    plan = plan_restore([ver("/proj/sub/a.py")], claude_dir=tmp_path / "c", to=root)
    (item,) = plan.items
    assert item.action == Action.SKIP_UNSAFE
    assert item.target == root / "proj" / "sub" / "a.py"
    assert item.reason == f"a file is in the way at {root / 'proj' / 'sub'}"
    apply_plan(plan, confirm=yes)
    assert (root / "proj" / "sub").read_bytes() == b"x"
```

Notes on the tests:
- The hostile-path test builds its control characters with chr(), so the source file holds no raw escape or bidi bytes.
- The greedy-wrap test is independent of Typer's panel layout. It slices from the epilog's first 20 characters and checks the greedy property: inside a paragraph, a line ends only if the next word would not fit in width - 2 (Rich pads the epilog by 1 column each side). At HEAD it fails at all three widths.
- If a sibling item changed `show`/`restore` matching so that one of the `_JSON_ERRORS` rows now succeeds, change only that row's arguments so it still hits the same error path. Keep 18 rows covering the same paths.
</context>

<tasks>

<task type="tracer" tdd="true">
  <name>Task 1: Write all 31 tests (RED), then route every error path through one JSON-aware exit (GREEN for the 20 JSON tests)</name>
  <files>tests/cli/test_commands.py, tests/cli/test_safety.py, src/unrm/cli/commands.py</files>
  <read_first>src/unrm/cli/commands.py (imports, app = typer.Typer, Ctx, _get, _emit_json, _e, _scan, _no_match, _ambiguous, _find_one, _restore_select, restore_cmd, show_cmd, _list, verify_cmd, doctor_cmd), tests/cli/test_commands.py (imports, env, run, js, _plain), tests/cli/test_safety.py (imports, yes)</read_first>
  <behavior>
    - test_json_errors_on_stdout (18 cases), test_json_error_escapes_hostile_path and test_json_ambiguous_lists_candidates fail at HEAD (stdout is empty, so json.loads raises) and pass after this task.
    - The other 11 new tests fail at HEAD and keep failing until Task 2.
    - Existing text-mode tests stay green: test_restore_unique_suffix_and_hint, test_restore_ambiguous_suffix, test_restore_project_filters, test_claude_dir_hint, test_parse_time_out_of_range_is_bad_parameter (Typer's usage box, SystemExit, exit 2).
  </behavior>
  <action>
RED first. Paste both test blocks from the context section, plus the pairwise import. Run `uv run pytest -q tests/cli` and confirm 31 new failures with nothing else failing, before touching src/.

GREEN, all in src/unrm/cli/commands.py (SE#9 / fix-plan 21):
- Imports: add `NoReturn` to the typing import, and `from typer.core import TyperGroup` in the third-party block (isort order).
- `_get(ctx, as_json: bool = False)`: after the assert, set `obj.json = obj.json or as_json`, with a one-line comment saying the per-command --json also routes errors to stdout. In `_list`, `show_cmd`, `restore_cmd`, `verify_cmd` and `doctor_cmd`, pass the command's `as_json`. Leave the existing `c.json or as_json` checks as they are, so lines the sibling items touched are not churned.
- Add `_fail(c: Ctx, code: int, msg: str, details: list[str] | None = None) -> NoReturn` next to `_e`, with the docstring "Fatal error: text on stderr, or with JSON output on, one JSON object on stdout." If `c.json`: `_emit_json(c, {"error": msg, "code": code})`, adding the key "details" only when details is non-empty. Otherwise print `unrm: ` + `_e(msg)` on c.err, then each detail as two spaces + `_e(d)`. Then raise `typer.Exit(code)`. The JSON keeps raw text, which `_emit_json` escapes. The terminal gets `_e` (clean plus markup escape). Never the other way round.
- Add `class _JsonErrors(TyperGroup)` directly above `app = typer.Typer(`, with the docstring "With JSON output on, usage errors raised after the root callback go to stdout as JSON." Override `invoke(self, ctx: Any) -> Any`. Use Any because TyperGroup.invoke's parameter is Typer's private vendored Context, and a narrower annotation fails mypy's override check (verified). Call `super().invoke(ctx)` inside try. Catch `typer.TyperException` (comment: Click's UsageError / BadParameter derive from it). If `ctx.find_object(Ctx)` is None or its `.json` is false, re-raise with a bare raise. Otherwise `_emit_json(c, {"error": e.format_message(), "code": e.exit_code})` and raise `typer.Exit(e.exit_code)` from None. Pass `cls=_JsonErrors` as the first argument of `typer.Typer(...)`. Ctx is defined further down the module. That is fine, because the method body looks it up at call time.
- `_scan`: replace the claude-dir-not-found stderr print and its exit with `_fail(c, USAGE, f"claude dir not found: {c.claude_dir} (set --claude-dir, UNRM_CLAUDE_DIR or CLAUDE_CONFIG_DIR)")`. Same text, escaped once by `_fail`.
- `_no_match`: drop the `c` parameter and return the message string instead of printing it. Drop the `unrm: ` prefix and the per-part `_e` calls, because `_fail` and the warning print escape it. Keep whatever hint text and other parameters vtv left. If vtv made it produce several lines, return the first and pass the rest as details.
- `_ambiguous(c, arg, recs) -> NoReturn`: `_fail(c, NOTHING, f"{len(recs)} files match {arg}; be more specific:", <the first 20 paths, sorted>)`.
- `_find_one`: when there are no records, `_fail(c, NOTHING, _no_match(path))`; otherwise `_ambiguous(...)`. Delete the trailing exit, which is now unreachable.
- `_restore_select`: delete the exit after `_ambiguous`. Collect `unmatched` messages (`_no_match(p)`) instead of printing them in the loop. After the loop, if nothing was found: append `f"nothing matches under --project {project}"` when project is set, then `_fail(c, NOTHING, unmatched[0], unmatched[1:])`. If something was found, print each unmatched message as a warning on c.err (`unrm: ` + `_e(msg)`), with a one-line comment that it is not fatal and stays on stderr because stdout carries the plan.
- `restore_cmd`: delete the block after `_restore_select` that printed the --project message and exited with NOTHING (`_restore_select` now fails itself). Replace the --force terminal refusal print-and-exit with `_fail(c, REFUSED, "--force needs an interactive terminal to confirm each overwrite")`. Inside `except FileExistsError as e:` call `_fail(c, REFUSED, str(e))`. The two `typer.BadParameter` raises and `parse_time` stay as they are: `_JsonErrors` turns them into JSON when JSON output is on.

Run `uv run pytest -q tests/cli -k "json_error or json_ambiguous"`: 20 pass. Then run all of tests/cli: the only failures left are the 11 Task 2 tests.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm && uv run pytest -q tests/cli -k "json_error or json_ambiguous"   # [HEAD=0 selected (tests absent); after RED EXPECT 20 failed; after GREEN EXPECT==20 passed, 0 failed]</automated>
    <automated>cd /Users/keelthebananapeel/unrm && C=src/unrm/cli/commands.py && [ "$(grep -v '^\s*#' $C | grep -c 'cls=_JsonErrors')" -eq 1 ] && [ "$(grep -v '^\s*#' $C | grep -c 'def _fail(')" -eq 1 ] && [ "$(grep -v '^\s*#' $C | grep -cE 'raise typer\.Exit\((USAGE|REFUSED)\)')" -eq 0 ] && [ "$(grep -v '^\s*#' $C | grep -cE 'raise typer\.Exit\(NOTHING\)')" -le 1 ]   # [HEAD: cls=0 EXPECT==1; _fail=0 EXPECT==1; USAGE/REFUSED exits=3 EXPECT==0; NOTHING exits=4 EXPECT<=1 (only _list's empty-result exit stays)]</automated>
  </verify>
  <done>All 31 new tests exist. At HEAD they fail (31 failed, 148 passed in tests/cli, confirmed in planning). After this task the 20 JSON-error tests pass, the existing text-mode error tests still pass, and only the 11 Task 2 tests still fail. Not committed yet.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 2: --version, RT-38 plan messages, reflowing epilogs, unfolded piped stderr (GREEN for the other 11 tests)</name>
  <files>src/unrm/cli/commands.py, src/unrm/cli/safety.py</files>
  <read_first>src/unrm/cli/commands.py (EPILOG, RESTORE_EPILOG, _print_plan, root), src/unrm/cli/safety.py (safe_target, _components, _escape, plan_restore's skip helper and the `t is None` branch)</read_first>
  <behavior>
    - test_version: `unrm --claude-dir <missing> --version list` prints exactly `unrm 0.1.0` (the importlib.metadata version) and exits 0. `--version` is listed in `unrm --help`.
    - test_file_in_the_way_reports_blocker: target = root/proj/sub/a.py, reason `a file is in the way at <root>/proj/sub`, action SKIP_UNSAFE, and the blocking file is unchanged after apply.
    - test_restore_inside_claude_dir_says_nothing_written and test_restore_exists_only_says_nothing_written: the last stdout line is `nothing written (<shared reason>)`, with exit codes 3 and 1 as today.
    - test_help_epilog_wraps_greedily (6 cases) and test_error_hint_not_folded pass.
    - test_real_restore_summary (`wrote 3 file(s) to ...; skipped 2`) and test_dry_run_says_nothing_written still pass.
  </behavior>
  <action>
--version (FT#13 / fix-plan 22), in commands.py: add `import importlib.metadata`. Above the `@app.callback` decorator add `_version(value: bool) -> None`: when value is true, `typer.echo(f"unrm {importlib.metadata.version('unrm')}")` and then raise `typer.Exit()`. Add a last parameter to `root`: `version: Annotated[bool, typer.Option("--version", callback=_version, is_eager=True, metavar="", help="Show the version and exit.")] = False`. `metavar=""` keeps `<bool>` out of the help, like the other flags. Use importlib.metadata, as the item asks, not `unrm.__version__`.

Help reflow (FT#12 / fix-plan 23), in commands.py: in EPILOG and RESTORE_EPILOG, end every line that continues a paragraph with a space and a backslash. Python then joins it to the next line, so each paragraph is one logical line and Rich reflows it to the terminal width. The source stays under 100 columns and the wording does not change. Leave the blank lines between paragraphs, and the backslash after the opening triple quote, as they are. Do not add a help-width setting (see the objective for why).

Piped stderr (FT#8), in `root`: give the err Console the same width rule as out, `width=None if sys.stderr.isatty() else 1000`. Keep its other arguments.

Nothing-written summary (RT-38, second half), in `_print_plan`'s non-dry branch: compute `reasons = {i.reason for i in items}`. If n > 0, keep the current `wrote {n} file(s) to {root}; skipped {k}` text. Else, if `len(reasons) == 1 and None not in reasons`, print `nothing written ({_e(reason)})`, with a one-line comment that one shared cause says more than counts. Else print `nothing written; skipped {len(items) - failed}`. Append `; failed {failed}` in every case, as today.

File in the way (RT-38, first half), in safety.py: add `_in_the_way(root: Path, original: str) -> tuple[Path, Path] | None` right after `safe_target`, with the docstring "(would-be target, blocking file) if a regular file sits where a folder is needed." Split with `_components` (None gives None), escape each part with `_escape`, then walk the non-final components below `os.path.abspath(root)` with `os.lstat` (an OSError, including a missing component, gives None). At the first component that is not a directory: if `stat.S_ISREG` is true, return `(Path(os.path.join(abs_root, *names)), Path(that component))`; otherwise return None. Symlinks, FIFOs and the like keep the generic unsafe message, because refusing symlinks is a security rule and not an obstacle. If the walk ends, return None. In `plan_restore`'s branch where the target is None: unless in_place, call `_in_the_way(root, v.path)`. When it returns a pair, call `skip(Action.SKIP_UNSAFE, f"a file is in the way at {blocker}", target)` and continue, with a one-line comment citing RT-38 (name the blocker and the real target, not the root). Otherwise fall through to the existing generic skip. The helper only changes the reason and target of an item that is already SKIP_UNSAFE: it never makes anything writable, and apply_plan only writes CREATE/OVERWRITE items.

Run `uv run pytest -q tests/cli`: everything passes.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm && uv run pytest -q tests/cli   # [HEAD=148 passed; final EXPECT 0 failed, 179 passed plus whatever the sibling items added]</automated>
    <automated>cd /Users/keelthebananapeel/unrm && C=src/unrm/cli/commands.py && [ "$(grep -v '^\s*#' $C | grep -c '"--version"')" -eq 1 ] && [ "$(grep -v '^\s*#' $C | grep -c 'importlib.metadata.version')" -eq 1 ] && [ "$(grep -v '^\s*#' $C | grep -c 'sys.stderr.isatty()')" -eq 1 ] && [ "$(grep -v '^\s*#' src/unrm/cli/safety.py | grep -c 'a file is in the way at')" -eq 1 ]   # [HEAD: 0,0,0,0 EXPECT==1,1,1,1]</automated>
    <automated>cd /Users/keelthebananapeel/unrm && uv run unrm --version && [ "$(uv run unrm --version)" = "unrm $(uv run python -c 'import importlib.metadata as m; print(m.version("unrm"))')" ]   # [HEAD: exit 2 "No such option" EXPECT prints "unrm 0.1.0", exit 0]</automated>
  </verify>
  <done>All 31 new tests pass and tests/cli has 0 failures. `unrm --version` prints `unrm 0.1.0`. Help epilogs reflow at any width. RT-38's two cases print the blocker and target, and `nothing written (...)`. Not committed yet.</done>
</task>

<task type="auto">
  <name>Task 3: Tick RT-38, full gates green, one atomic commit</name>
  <files>docs/review/red-team.md, tests/cli/test_commands.py, tests/cli/test_safety.py, src/unrm/cli/commands.py, src/unrm/cli/safety.py</files>
  <action>
In docs/review/red-team.md, change `- [ ] RT-38` to `- [x] RT-38` and add one sub-bullet after its existing two, in the RT-32 style: `  - Status (fix-plan item 23, 2026-12-15): fixed. A regular file where a folder is needed now gives target = the would-be file and the reason "a file is in the way at <path>" (action and exit code unchanged; --in-place still says "not safe"). A restore that writes nothing prints "nothing written (<reason>)" when every item shares one reason, e.g. "nothing written (output folder is inside the claude dir)".`

Run the gates from CLAUDE.md, in order: `uv run pytest -q`, then `uv run ruff check . && uv run ruff format --check .`, then `uv run mypy src`. Fix anything they flag, in the five touched files only. If the format check fails, run `uv run ruff format` on those files. All must exit 0.

Then make exactly one commit with only the five files, staged by explicit path. Subject: `fix(cli): JSON errors on stdout, --version, clearer restore messages (fix-plan 21-23)`. Body, two or three short lines: with --json every error is one {"error", "code"} object on stdout and exit codes are unchanged; `unrm --version`; RT-38 messages name the blocking file and say "nothing written"; help epilogs reflow to the terminal width. End the message with a blank line and then exactly `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Do not push.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy src && [ "$(git show --stat --format= HEAD | grep -c '|')" -eq 5 ] && [ "$(grep -c '^- \[x\] RT-38' docs/review/red-team.md)" -eq 1 ] && [ "$(git log -1 --format=%B | grep -cF 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>')" -eq 1 ]   # [HEAD: RT-38 ticked=0 EXPECT==1; HEAD commit 995e459 touches .planning docs, EXPECT the new commit touches exactly 5 files; full pytest HEAD=472 passed, EXPECT 0 failed]</automated>
  </verify>
  <done>Full pytest, ruff check, ruff format --check and mypy all pass. RT-38 is ticked with a status line. HEAD is one new commit touching exactly the five files and ending with the Co-Authored-By line. Nothing is pushed.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| CLI arguments -> error text | Paths and times the user typed are echoed in error messages (no-match hint, BadParameter text). |
| transcript paths (untrusted) -> error text and plan reasons | Ambiguous-match candidates in `details`, and paths in plan items, come from logs. They can hold escapes, bidi controls, markup or `..`. |
| filesystem state -> plan reason | `_in_the_way` names an existing file below the output root. |
| stdout JSON -> scripts | With --json, scripts parse stdout, so it must hold exactly one valid JSON document. |

ASVS L1 assessment: no new write path, no new input parser, no dependency. The risks are output-channel integrity and escaping, which the tests below cover.

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261215-vty-01 | Tampering (terminal escape / bidi injection) | `_fail` text branch, warning prints, `_print_plan` nothing-written line | medium | mitigate | Every untrusted string reaches the terminal through `_e` (clean() plus Rich markup escape): `_fail` escapes msg and each detail, the restore warnings and the shared-reason line use `_e`, and Typer's own usage box is unchanged. Existing hostile-name tests in tests/cli stay green |
| T-261215-vty-02 | Tampering (broken or injected JSON) | `_fail` JSON branch, `_JsonErrors.invoke` | medium | mitigate | Both write only through `_emit_json`, which `\u`-escapes C0/C1/bidi/zero-width characters and keeps the stdout-encoding fallback. test_json_error_escapes_hostile_path proves no raw ESC or U+202E on stdout and an exact round trip |
| T-261215-vty-03 | Repudiation / integrity of machine output | JSON error contract | low | mitigate | test_json_errors_on_stdout asserts, for 18 paths, that stdout parses as one object with only error/code/details, stderr is empty, and the exit code is unchanged |
| T-261215-vty-04 | Elevation (a refused target made writable) | safety `_in_the_way` | medium | mitigate | Display-only: it runs only after safe_target has refused, keeps action SKIP_UNSAFE, stops at symlinks (generic message), and apply_plan writes only CREATE/OVERWRITE. test_file_in_the_way_reports_blocker asserts the action and that the blocking file is untouched after apply |
| T-261215-vty-05 | Information disclosure | paths from logs in `details` and in plan reasons | low | accept | The same paths are already printed by text-mode errors and by `list --json`. A local CLI reading the user's own logs, with no network |
| T-261215-vty-06 | Denial of service (usage errors not covered) | root-level parse errors, unknown command, per-command --json with a parse error | low | accept | These keep Typer's stderr box and exit 2, so a script sees an empty stdout and a nonzero code. Covering them needs Typer's private `_main` path; documented in the objective |
| T-261215-vty-SC | Tampering | npm/pip/cargo installs | high | accept | No package installs or dependency changes. importlib.metadata and itertools.pairwise are stdlib, and typer.core.TyperGroup comes from the already-locked Typer. The package-legitimacy gate does not apply |
</threat_model>

<verification>
- `uv run pytest -q tests/cli -k "json_error or json_ambiguous"` [after RED EXPECT 20 failed; final EXPECT 20 passed]
- `uv run pytest -q tests/cli` [HEAD=148 passed; final EXPECT 0 failed, 31 new tests passing]
- commands.py, comment lines excluded: `cls=_JsonErrors` [HEAD=0 EXPECT==1], `def _fail(` [HEAD=0 EXPECT==1], `raise typer\.Exit\((USAGE|REFUSED)\)` [HEAD=3 EXPECT==0], `raise typer\.Exit\(NOTHING\)` [HEAD=4 EXPECT<=1], `"--version"` [HEAD=0 EXPECT==1], `importlib.metadata.version` [HEAD=0 EXPECT==1], `sys.stderr.isatty()` [HEAD=0 EXPECT==1]
- safety.py: `a file is in the way at` [HEAD=0 EXPECT==1]
- `uv run unrm --version` prints `unrm 0.1.0` [HEAD: exit 2]
- docs/review/red-team.md: `^- \[x\] RT-38` [HEAD=0 EXPECT==1]
- Full gates: `uv run pytest -q` (HEAD 472 passed), `uv run ruff check . && uv run ruff format --check .`, `uv run mypy src`: all exit 0
- `git show --stat HEAD` lists exactly the five files, and the message ends with the Co-Authored-By line. Nothing is pushed.
</verification>

<success_criteria>
- With JSON output on, each covered error path gives one `{"error", "code"}` object on stdout (plus `details` for ambiguous matches), nothing on stderr, and the same exit code as before. Text mode is unchanged.
- `unrm --version` prints the installed package version and exits 0 before any other processing.
- RT-38: the file-in-the-way case names the blocker and the would-be target. A restore that writes nothing says `nothing written (...)`, not `wrote 0 file(s) to <folder never created>`.
- Help epilogs reflow cleanly at 60/80/120 columns, and piped stderr hints are not folded.
- One atomic commit, five files, all gates green, ~/.claude untouched, no network, nothing installed, not pushed.
</success_criteria>

<output>
Create `/Users/keelthebananapeel/unrm/.planning/quick/261215-vty-fix-plan-items-21-23-json-errors-version-messages/261215-vty-SUMMARY.md` when done
</output>
