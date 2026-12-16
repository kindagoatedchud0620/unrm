---
phase: quick-261216-cie
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - src/unrm/cli/commands.py
  - tests/cli/test_finding.py
  - docs/review/fix-plan.md
autonomous: true

must_haves:
  truths:
    - "`unrm list --glob` with 20 consecutive `**/` before README.md (relative, and anchored at /w/proj/) lists the same 3 READMEs as `**/README.md`, and the command returns in under 1 s"
    - "Collapsing consecutive `**/` runs into one `**/` changes no match result: every existing test_glob_rules row passes unchanged"
    - "A glob with more than 6 separate (non-adjacent) `**/` parts is refused as a usage error: exit 2, and under --json stdout is one {\"error\", \"code\": 2} object. Exactly 6 still runs (exit 1 on no match, not 2)"
    - "Worst case per path is bounded: at most 2**6 = 64 fnmatchcase calls, whatever the user types"
  artifacts:
    - path: src/unrm/cli/commands.py
      provides: "_MAX_GLOBSTARS = 6; _glob collapses consecutive **/ runs (re.sub) and raises typer.BadParameter above the cap"
    - path: tests/cli/test_finding.py
      provides: "test_glob_many_globstars_fast (2 params) and test_glob_globstar_cap"
    - path: docs/review/fix-plan.md
      provides: "one Follow-ups bullet recording item 16"
  key_links:
    - from: src/unrm/cli/commands.py
      to: src/unrm/cli/commands.py
      via: "_glob is the one shared matcher: _glob_matcher (list/missing/removed --glob) and _matcher (restore/show globs with a /) both call it, so the fix lands once"
    - from: src/unrm/cli/commands.py
      to: src/unrm/cli/commands.py
      via: "typer.BadParameter raised inside a command body -> _JsonErrors.invoke -> {error, code: 2} on stdout when the command's own --json is set (_get sets c.json); exit 2 otherwise"
---

<objective>
HANDOFF item 16: `_glob` in src/unrm/cli/commands.py splits the pattern on `**/` and tries every on/off choice, so n `**/` parts cost 2**n fnmatchcase calls per path. `**/` written 20 times in a row means 1,048,576 patterns per path (minutes; the fnmatch compile cache of 32768 thrashes).

Fix, chosen and measured in a scratch prototype (source untouched):

1. Collapse runs of consecutive `**/` into one `**/` before splitting. This is exact: `**/` means "nothing, or any text ending in /" (`(?:.*/)?`), and two of those in a row mean the same as one. A 20,000-case random comparison against the current code found no difference. With it, the 20-`**/` glob lists the right files in 0.05 s.
2. Bound the worst case with a CAP, not one big regex. Non-adjacent `**/` parts (`a/**/a/**/...`) still double the work each. Measured on a 30-folder path: the current expansion costs 0.4 ms per path at 8 parts and 1.8 ms at 10. A single regex where each `**/` becomes `(?:.*/)?` is far worse, because Python's re backtracks: 0.37 s per path at 8 parts and 7.4 s at 12. Also, fnmatch.translate output differs by version (3.14 ends in `\z` and uses atomic groups), so cutting its pieces apart is fragile. So above `_MAX_GLOBSTARS = 6` separate `**/` parts (64 patterns per path), `_glob` raises `typer.BadParameter`. That is a usage error (exit 2), and the existing `_JsonErrors.invoke` already turns it into JSON under --json. No real typed glob has 7 separate `**/` parts. An exact linear matcher (DP) would lift the cap, but it means rewriting fnmatch's `[...]` classes, which is too much for this item. The `shortcut:` comment records that.

Output: the fix in `_glob`, two tests in tests/cli/test_finding.py, one Follow-ups line in docs/review/fix-plan.md, one commit.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@CLAUDE.md
@HANDOFF.md
@src/unrm/cli/commands.py
@tests/cli/test_finding.py

Ground rules (CLAUDE.md 1-8): ~/.claude is read-only; no real log content anywhere; no network; ask before pushing or installing. This item uses only the fake engine fixture `fake` in tests/cli/test_finding.py (synthetic /w/proj paths), so no logs are touched.

Earlier siblings in this batch also edit src/unrm/cli/commands.py (261216-ci8, -ci9, -cia, -cib) and tests/cli/test_finding.py (-ci8, probably -cib), and -ci9 appends to docs/review/fix-plan.md Follow-ups. Items run one after another on one checkout, so there is no logical dependency. Re-read each file before editing and don't trust HEAD line numbers. If -ci9 has already reworked `_JsonErrors`, BadParameter raised in a command body must still come out as {error, code} JSON (its plan keeps every existing case).

Facts checked at HEAD 61d508d:
- `_glob(path, pattern)` (around line 226) is called from `_matcher` (`any(_glob(path, k) for k in keys)`, restore/show args that hold a glob and a "/") and from `_glob_matcher` (`_glob(path, "*/" + p.rstrip("/"))`, relative --glob). Nothing else calls it; the TUI search has its own matcher.
- `re` and `typer` are already imported in commands.py. `itertools` is still needed by `_glob`.
- `unrm list --since garbage --json` (a BadParameter raised in the command body) prints {"error": "Invalid value: ...", "code": 2} on stdout and exits 2. That is the same path the cap error takes.
- The `fake` fixture's FILES hold 3 READMEs (READMES) and no path with an `a/a/` run, so `a/**/` repeated 6 or 7 times followed by `x` matches nothing.
</context>

<tasks>

<task type="tracer" tdd="true">
  <name>Task 1: Collapse repeated **/ and cap separate ones in _glob (red tests first)</name>
  <files>tests/cli/test_finding.py, src/unrm/cli/commands.py</files>
  <behavior>
    - test_glob_many_globstars_fast, parametrized over prefix "" and "/w/proj/": `run("list", "--glob", prefix + "**/" * 20 + "README.md", "--json")` takes under 1 s (time.perf_counter around the run call), exits 0, and `paths_of(r) == READMES`. The "" row goes through `_glob_matcher`; the "/w/proj/" row is anchored, so it goes through `_matcher` and `_keys`.
    - test_glob_globstar_cap: `run("list", "--glob", "a/**/" * 7 + "x", "--json")` exits 2, and `json.loads(r.stdout)` has `code == 2` and an `error` that contains "**/". `run("list", "--glob", "a/**/" * 6 + "x", "--json").exit_code == 1` (the boundary still runs: no match, not a usage error).
  </behavior>
  <action>
RED. In tests/cli/test_finding.py add `import time` to the stdlib imports, keeping isort order. Add the two tests from `<behavior>` right after `test_glob_rules`, using the existing `fake` fixture, `run`, `paths_of` and `READMES`. Give the speed test a one-line comment: HANDOFF item 16, 20 `**/` used to mean 2**20 patterns per path. Then show red:
- the cap test fails fast at HEAD (exit 1, not 2): `uv run pytest -q tests/cli/test_finding.py -k globstar_cap`.
- the speed test would run for minutes at HEAD, so run it under a 20 s alarm and expect it to be killed (exit 142): `perl -e 'alarm 20; exec @ARGV' .venv/bin/python -m pytest -q tests/cli/test_finding.py -k many_globstars; echo "exit=$?"`. The exec matters: the alarm has to kill python itself, not a uv wrapper that would leave pytest running.

GREEN. In src/unrm/cli/commands.py, change only `_glob` and add one module constant directly above it:
- `_MAX_GLOBSTARS = 6`, with a one-line why comment: each separate "**/" doubles the fnmatch patterns tried, and 2**6 = 64 per path is the bound.
- Make the first statement of `_glob` build `parts` from the pattern after `re.sub(r"(?:\*\*/)+", "**/", pattern)`, then `.split("**/")`. Add a one-line comment saying "**/**/" means the same as "**/". Keep the docstring.
- Next: when `len(parts) - 1 > _MAX_GLOBSTARS`, raise `typer.BadParameter(f"a glob may have at most {_MAX_GLOBSTARS} separate **/ parts")`. Don't echo the pattern. For `_matcher` it's a canon key form, not what the user typed, and the message is clear without it. This raises lazily, on the first path checked. With an empty index nothing is checked and the command ends with nothing matched, which is harmless. Note that in the SUMMARY; don't add call-site checks.
- Leave the `any(fnmatch.fnmatchcase(...) for seps in itertools.product(...))` expression exactly as it is.
- Replace the existing `shortcut:` comment in `_glob` with one that states the new limit and when to upgrade, in the form `# shortcut: <limit>, <when to upgrade>`, e.g. that it still tries 2**n patterns for n separate "**/" so n is capped at _MAX_GLOBSTARS, and that an exact DP matcher would lift the cap (one regex with (?:.*/)? backtracks worse, measured). Lines stay within 100 columns.
Don't touch `_matcher`, `_glob_matcher`, `_JsonErrors` or any other function. The fix lives once, in the shared matcher.

Run the two new tests (green) and the whole test_finding.py file. Every existing test_glob_rules row must still pass, which shows the collapse changed no match.
  </action>
  <verify>
    <automated>uv run pytest -q tests/cli/test_finding.py -k globstar   [HEAD=0 EXPECT==3] (count of passed tests; at HEAD 0 are selected and pytest exits 5)</automated>
    <automated>uv run pytest -q tests/cli/test_finding.py   [HEAD=43 EXPECT>=46] (count of passed tests, 0 failed)</automated>
    <automated>set -o pipefail; grep -v '^\s*#' src/unrm/cli/commands.py | grep -c '_MAX_GLOBSTARS'   [HEAD=0 EXPECT>=2]</automated>
    <automated>grep -cF 're.sub(r"(?:\*\*/)+", "**/", pattern)' src/unrm/cli/commands.py   [HEAD=0 EXPECT==1]</automated>
    <automated>grep -c 'globstar' tests/cli/test_finding.py   [HEAD=0 EXPECT>=2]</automated>
  </verify>
  <done>With 20 consecutive `**/`, --glob lists the 3 READMEs in under 1 s, both relative and anchored. 7 separate `**/` give exit 2 with a JSON usage error; 6 still run. All earlier test_finding.py tests pass. The red state was seen before the fix: the cap test failed, and the speed test was killed by the 20 s alarm.</done>
</task>

<task type="auto">
  <name>Task 2: Follow-ups line, four gates, one commit</name>
  <files>docs/review/fix-plan.md</files>
  <action>
Item 16 has no RT number, so per HANDOFF "Workflow per item" step 6, append one bullet at the end of the "## Follow-ups found while planning Phase 2" list in docs/review/fix-plan.md. Re-read the file first, because sibling 261216-ci9 may have appended there already. The bullet: "Item 16 (window B): consecutive `**/` in a glob collapse to one (same matches), so 20 of them in a row run in milliseconds. More than 6 separate `**/` parts is a usage error (exit 2), because each one doubles the fnmatch patterns tried. One regex with `(?:.*/)?` was measured and backtracks worse (0.37 s per deep path at 8 parts)."

Run the four gates as separate commands. All must pass: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`. If ruff format complains, run `uv run ruff format` on the two edited .py files only, then re-check.

Commit exactly the three files on fix/bugs-8-22, with `git add` naming each path. Leave untracked .planning files out of the commit unless the batch coordinator says otherwise. Subject: `fix(cli): collapse repeated **/ in globs and cap separate ones (item 16)`. Add a short body: what collapsed, the cap of 6 and why. End the message with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Don't push.
  </action>
  <verify>
    <automated>uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy src</automated>
    <automated>grep -c "Item 16" docs/review/fix-plan.md   [HEAD=0 EXPECT==1]</automated>
    <automated>git -C /Users/keelthebananapeel/unrm-b show --stat --format= HEAD   [EXPECT: exactly src/unrm/cli/commands.py, tests/cli/test_finding.py, docs/review/fix-plan.md]</automated>
    <automated>set -o pipefail; git -C /Users/keelthebananapeel/unrm-b log -1 --format=%B | grep -cE '^fix\(cli\): collapse repeated|^Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>$'   [HEAD=0 EXPECT==2]</automated>
  </verify>
  <done>All four gates are green. One commit on fix/bugs-8-22 touches exactly the three files and ends with the Co-Authored-By line. Nothing is pushed. The SUMMARY states the bound chosen (collapse plus a cap of 6, not one regex) with the measured numbers, and notes the lazy raise on an empty index.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| argv -> matcher | The user's --glob value and restore/show path args become fnmatch patterns run against every log key |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261216-cie-01 | Denial of service | `_glob` in commands.py | low | mitigate | Collapse consecutive `**/` (exact) and refuse more than `_MAX_GLOBSTARS = 6` separate `**/` with BadParameter, so work per path is at most 64 fnmatchcase calls. fnmatch's own `*` handling is already non-backtracking per pattern. test_glob_many_globstars_fast and test_glob_globstar_cap pin both |
| T-261216-cie-02 | Information disclosure | BadParameter message | low | mitigate | The message has no pattern text in it (fixed wording plus the cap number), so nothing user- or log-derived is echoed; under --json it goes through the existing `_emit_json` escaping |
| T-261216-cie-SC | Tampering | npm/pip/cargo installs | high | mitigate | No packages installed or added by this plan; nothing to gate |
</threat_model>

<verification>
- `uv run pytest -q tests/cli/test_finding.py -k globstar`: 3 passed (red before the fix: the cap test failed, the speed test was killed by the 20 s alarm)
- All existing test_glob_rules rows unchanged and passing
- Gates: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, all green
</verification>

<success_criteria>
- A glob with 20 `**/` parts finishes in under 1 s and still matches (HANDOFF item 16 test)
- The worst case is bounded by a cap of 6 separate `**/` parts (64 patterns per path), stated in the code's `shortcut:` comment and in the SUMMARY
- One commit, three files, trailer present, not pushed
</success_criteria>

<output>
Create `.planning/quick/261216-cie-item-16-glob-with-many-parts-expands-to-2-n-patterns-glob-in/261216-cie-SUMMARY.md` when done
</output>
