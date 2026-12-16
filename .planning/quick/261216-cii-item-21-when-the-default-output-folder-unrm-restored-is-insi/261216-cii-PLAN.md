---
phase: quick-261216-cii
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - tests/cli/test_commands.py
  - src/unrm/cli/commands.py
autonomous: true
requirements:
  - HANDOFF-21

estimate:
  tokens: 30000
  raw_tokens: 30000
  tasks: 2
  confidence: low   # estimate-calibration: factor 1, 0 samples

must_haves:
  truths:
    - "A `restore` that writes into the default `./unrm-restored/<time>/` folder, run from a folder that has a `.git` folder or a `.git` file in it or in any parent, prints exactly one stderr line containing `add unrm-restored/ to .gitignore or use --to`"
    - "The hint never appears on stdout. With `--json`, stdout still parses as JSON and the hint is on stderr only"
    - "No hint with `--dry-run`, with `--to <dir>` (even inside the git tree), with `--in-place`, when nothing was written (the default folder was never created), or when no `.git` is found walking up"
    - "Git detection runs no git command; it only checks for a `.git` entry at each parent folder with os.path.exists"
  artifacts:
    - path: src/unrm/cli/commands.py
      provides: "_in_git_tree(path: Path) -> bool next to _stdout_is_tty; one c.err.print hint at the end of restore_cmd"
    - path: tests/cli/test_commands.py
      provides: "test_restore_hints_gitignore_in_git_tree (parametrized: .git folder, .git file) and test_restore_no_git_hint_when_not_needed, in the restore section"
  key_links:
    - from: src/unrm/cli/commands.py
      to: src/unrm/cli/safety.py
      via: "restore_cmd reads plan.fresh and plan.root after safety.apply_plan (apply_plan may move plan.root to <stamp>-N, so read it after apply)"
---

<objective>
Item 21 from HANDOFF.md: by default `unrm restore` writes into `./unrm-restored/<time>/` under the current folder. If that folder is inside a git work tree, the restored files show up as untracked files. After a restore that actually wrote the default folder, print one hint line on stderr: `unrm: output is inside a git repo; add unrm-restored/ to .gitignore or use --to`.

Purpose: users don't commit restored copies by accident.
Output: a hint in `restore_cmd` in `src/unrm/cli/commands.py`, plus two tests in `tests/cli/test_commands.py` that build a fixture with a `.git` folder or file.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@./CLAUDE.md
@./HANDOFF.md
@.planning/STATE.md

Ground rules (CLAUDE.md, non-negotiable, copy into any subagent brief): 1) `~/.claude` is read-only; tests use the `env` fixture (fake claude dir in tmp_path), never the real one. 2) No real log content in the repo, tests, commits or reports. 3) No network. 4) Restore never destroys data. 5) Every log path is untrusted. 6) Write our own code. 7) Ask before pushing or installing anything. 8) README claims must be measured.

Facts the executor needs (already checked at HEAD d4d19b1):
- `restore_cmd` (src/unrm/cli/commands.py, `@app.command("restore", ...)`) ends like this: it calls `safety.apply_plan` unless `dry_run`, then either `_emit_json(c, _plan_json(...))` or `_print_plan(...)`, then `raise typer.Exit(_restore_code(items))`. The hint goes between the output block and that `raise`.
- `safety.RestorePlan.fresh` is True only for the default `./unrm-restored/<time>/` root (False for `--to` and `--in-place`). `plan.root` is absolute: `os.path.abspath("unrm-restored") / <stamp>[-N]`. `apply_plan` only creates the root when at least one item is a write, and it may rebase `plan.root` to `<stamp>-N`, so read `plan.root` after apply.
- `Ctx.err` is a stderr Rich Console with width 1000 when piped, so the line is not wrapped in tests. Existing stderr notes use the `unrm: ` prefix (see `_restore_select`).
- `os` and `Path` are already imported in commands.py. ruff line-length is 100. Target is py310.
- The tests use the `env` fixture (cwd = tmp_path/work, a FakeEngine with `/proj/src/gone.py` restorable), `run(*args)`, and `js(r)`. CliRunner splits `r.stdout` and `r.stderr`. See `test_restore_default_root` and `test_restore_same_second_gets_new_root`.
- TUI restores (src/unrm/tui/app.py) also use the default root. They are out of scope: this item is the CLI hint line only.
</context>

<tasks>

<task type="tracer" tdd="true">
  <name>Task 1: red test, then the stderr hint in restore_cmd</name>
  <files>tests/cli/test_commands.py, src/unrm/cli/commands.py</files>
  <behavior>
    - Test A, `test_restore_hints_gitignore_in_git_tree`, parametrized over kind "dir" or "file". Using `work, _ = env`, create `work / ".git"` (for "dir", mkdir; for "file", write_text with `gitdir: /nowhere` plus a newline, the way worktrees and submodules do). Make `work / "a" / "b"`, then monkeypatch.chdir into it so the test proves the walk goes up. Then `run("restore", "/proj/src/gone.py")` should give exit_code 0, `r.stderr.count(HINT) == 1`, and HINT not in `r.stdout`. Then `run("restore", "/proj/src/gone.py", "--json")` should give exit_code 0, `js(r)` parses and has a "root" key, HINT not in `r.stdout`, and HINT in `r.stderr`. HINT is a module-level test constant equal to `add unrm-restored/ to .gitignore or use --to`.
    - Test B, `test_restore_no_git_hint_when_not_needed(env)`. With no `.git` anywhere above `work`, `run("restore", "/proj/src/gone.py")` gives exit 0 and HINT not in `r.stderr`. Then `(work / ".git").mkdir()`. With `--dry-run`, HINT is in neither stdout nor stderr. With `--to str(work / "out")`, a folder inside the git tree, the restore exits 0 and HINT is not in `r.stderr`.
  </behavior>
  <action>
    RED: add HINT and tests A and B to tests/cli/test_commands.py in the restore section, right after `test_restore_same_second_gets_new_root` and `test_restore_lost_race_reports_new_root`. Reuse the existing `env`, `run`, `js` and `monkeypatch` fixtures; add no new fixture file. Run `uv run pytest -q tests/cli/test_commands.py -k "git_hint or gitignore"` and confirm test A fails, both parametrizations, because the hint is missing. Test B passes already; it guards against false positives. Record the red output for the summary.

    GREEN, in src/unrm/cli/commands.py:
    1. Next to `_stdout_is_tty`, add a private helper `_in_git_tree(path: Path) -> bool`. It returns True if `os.path.exists(p / ".git")` for any p in `(path, *path.parents)`. The docstring is one line: a .git folder or file (worktree, submodule) at or above path. Use os.path.exists, not Path.exists: on Python 3.10 and 3.11, Path.exists raises PermissionError on an unreadable parent, and os.path.exists returns False. Run no git command.
    2. In `restore_cmd`, after the `if c.json or as_json: ... else: _print_plan(...)` block and before `raise typer.Exit(_restore_code(items))`, add one guarded line. Print `c.err.print("unrm: output is inside a git repo; add unrm-restored/ to .gitignore or use --to")` only when `not dry_run and plan.fresh and os.path.isdir(plan.root) and _in_git_tree(plan.root.parent)`. plan.root.parent is the absolute `<cwd>/unrm-restored`, so its parents are the cwd and everything above it. That is the walk the item asks for. `plan.fresh` leaves out `--to` and `--in-place`. `os.path.isdir(plan.root)` leaves out restores that wrote nothing (apply_plan never created the folder), and `dry_run` keeps the guard readable. The string is a constant, so it needs no `_e()`. Put it on stderr in both text and JSON mode, never on stdout.
    3. Keep every line at 100 columns or less (let `uv run ruff format` wrap the call if needed). Change nothing else: no README or docs edits, and nothing in safety.py or the TUI.

    Then run the same -k command and confirm it is green.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q tests/cli/test_commands.py -k "git_hint or gitignore or restore"</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && grep -cF "add unrm-restored/ to .gitignore or use --to" src/unrm/cli/commands.py</automated> [HEAD=0 EXPECT==1]
  </verify>
  <done>Test A failed before the change, for both the .git folder and the .git file, and passes after it. Test B passes. All existing restore tests still pass. The hint literal appears once in commands.py. Git detection is only the os.path.exists walk; no git process is started (check in review of the diff).</done>
</task>

<task type="auto">
  <name>Task 2: four gates and one commit</name>
  <files>src/unrm/cli/commands.py, tests/cli/test_commands.py</files>
  <action>
    Run the four HANDOFF gates as separate commands, and fix anything they flag in the two files of this item only: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`. If ruff format complains, run `uv run ruff format src/unrm/cli/commands.py tests/cli/test_commands.py`, then re-check. Then make exactly one commit on branch fix/bugs-8-22 that stages only src/unrm/cli/commands.py and tests/cli/test_commands.py (do not stage `.planning/quick-batches/` or COORD.md). Subject line: `feat(cli): hint to gitignore unrm-restored/ inside a git repo (item 21)`. The body is one or two sentences on the walk-up .git check and on stderr only, with no hint on dry-run, --to or --in-place. End the message with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never push. Item 21 has no RT-xx box in docs/review/red-team.md, so there is no tick. fix-plan.md housekeeping belongs to sibling item 261216-cik, so leave docs/review/fix-plan.md alone.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy src && test "$(git log -1 --format='%(trailers:key=Co-Authored-By,valueonly)')" = "Claude Opus 5.5 <noreply@anthropic.com>"</automated>
  </verify>
  <done>All four gates pass. HEAD is one new commit that touches exactly src/unrm/cli/commands.py and tests/cli/test_commands.py (`git show --stat HEAD`), and its message ends with the Co-Authored-By line. Nothing is pushed.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| local filesystem -> CLI | the existence checks for .git in the cwd's parent folders (local, trusted to the user; no log content involved) |
| CLI -> JSON consumers | stdout carries the machine-readable plan; the hint must never corrupt it |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261216-cii-01 | Tampering | restore --json stdout | medium | mitigate | the hint is printed with c.err (stderr) only; test A asserts that js(r) still parses and that HINT is not in stdout |
| T-261216-cii-02 | Denial of Service | _in_git_tree | low | mitigate | os.path.exists swallows OSError (unreadable parents) instead of crashing a restore that already wrote its files; the walk is bounded by path depth |
| T-261216-cii-03 | Information Disclosure | hint text | low | accept | the line is a constant string with no path or log content, so no untrusted text reaches the terminal |
| T-261216-cii-SC | Tampering | npm/pip/cargo installs | high | mitigate | no package installs in this item; nothing to vet |
</threat_model>

<verification>
- `uv run pytest -q tests/cli/test_commands.py -k "git_hint or gitignore"`: red before the commands.py change, green after.
- The four gates are green: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`.
- `git show --stat HEAD` lists only src/unrm/cli/commands.py and tests/cli/test_commands.py.
</verification>

<success_criteria>
- A default-root restore inside a git work tree (a .git folder or file at the cwd or above) prints exactly one stderr hint line containing "add unrm-restored/ to .gitignore or use --to".
- No hint on stdout, and none with --dry-run, --to, --in-place, when nothing was written, or outside a git tree.
- One commit, gates green, not pushed.
</success_criteria>

<output>
Create `.planning/quick/261216-cii-item-21-when-the-default-output-folder-unrm-restored-is-insi/261216-cii-SUMMARY.md` when done. Include the red test output (counts and test names only), the commit hash, and the touched files.
</output>
