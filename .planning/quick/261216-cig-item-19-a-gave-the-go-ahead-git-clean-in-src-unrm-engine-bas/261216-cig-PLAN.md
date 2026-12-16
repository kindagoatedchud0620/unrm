---
phase: quick-261216-cig
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - src/unrm/engine/bash.py
  - tests/engine/test_bash.py
  - tests/engine/test_redteam.py
  - docs/review/fix-plan.md
autonomous: true

must_haves:
  truths:
    - "`git clean --dry -fdx`, `--dry-r -fd`, `--dr src`, `--d -fd`, `--inter -fd` and `--i src` produce no ops, so a file Claude wrote under the cwd stays EXACT (at HEAD each one taints: a ('tree', cwd, 'clean') or an untrackedtree op)"
    - "Words that are not a prefix of --dry-run or --interactive keep the current tainting result: `--no-dry -fd`, `--no-inter -fd`, `--f -d`, `-fd --q`, `--n -fd` (git rejects it as ambiguous) and `-fd --dry-run-x` each still give [('tree', '/w/p', 'clean')]"
    - "Every existing case in test_git_clean_flags, test_git_worktree_rewrites_untrack_repo_files and test_cd_and_read_only_dir_operands_do_not_taint still passes unchanged"
    - "Both callers of _git_clean (the `clean` branch of _git_repo_wide and the `elif sub == \"clean\"` branch in parse()) get the fix through the one shared function"
  artifacts:
    - path: src/unrm/engine/bash.py
      provides: "_git_clean returns None when a long-option word is any prefix of --dry-run or --interactive"
    - path: tests/engine/test_bash.py
      provides: "test_git_clean_abbreviations: the parser-level abbreviation matrix (no-taint prefixes plus still-tainting neighbours)"
    - path: tests/engine/test_redteam.py
      provides: "end-to-end rows: `git clean --dry -fdx` and `git clean --inter -fd` leave src/e.py EXACT; `git clean --no-dry -fd` makes sub/d.txt UNKNOWN with stale_by.command set"
    - path: docs/review/fix-plan.md
      provides: "one Follow-ups line recording the abbreviated-exclude and last-flag-wins gaps found while planning item 19"
  key_links:
    - from: src/unrm/engine/bash.py
      to: src/unrm/engine/records.py
      via: "_git_clean -> None means no ('tree', cwd, 'clean') op, so the Scanner emits no unknown_tree event and the file keeps its EXACT version"
---

<objective>
HANDOFF item 19 (A gave the go-ahead to edit this engine file): `_git_clean` in src/unrm/engine/bash.py only knows the full option names `--dry-run` and `--interactive`. git accepts any unique prefix of a long option, so `git clean --dry -fdx` or `git clean --inter -fd` removes nothing, yet unrm taints the whole cwd tree (bare form) or the named path (with operands). Every file Claude wrote there loses its exact label for no reason.

Grounded in planning (git 2.56.1, scratch repo). The parser was probed at d4d19b1 and probed again after the branch was rebased onto main 1c107ec (tip d523562), with the same results:
- git clean's long options are --quiet, --dry-run, --force, --interactive and --exclude, each with a --no- form except --exclude. Only --dry-run starts with `d` and only --interactive starts with `i`, so every prefix from `--d` up to `--dry-run`, and from `--i` up to `--interactive`, is a dry or interactive run. git printed "Would remove" for --d, --dr, --dry and --dry-r, and opened the interactive prompt for --i and --inter.
- `--no-d`, `--no-dry` and `--no-i` are negations, so git really cleans. `--n` fails with "ambiguous option: n (could be --no-force or --no-interactive)". `--q` and `--f` ran a real clean.
- At HEAD, `git clean --dry -fdx`, `--dry-r -fd`, `--d -fd` and `--inter -fd` each give [('tree', '/w/p', 'clean')], and `git clean --i src` gives [('untrackedtree', '/w/p/src')]. That is the bug.

Fix: a prefix match in the one shared function. Both callers (`_git_repo_wide` and parse()'s git `clean` branch) go through `_git_clean`, so no other code changes.

Safety direction: a word only counts as dry or interactive when it starts with `--` and the full option name starts with that word, never the other way round. `--no-dry`, `--dry-run-x`, `--n`, `--f` and `--q` all keep tainting. Over-tainting is the safe side here, and under-tainting is the bug class we must not add.

Out of scope, recorded as a Follow-up and not fixed, because A approved only the dry and interactive abbreviations:
- `git clean -fd --excl build`, and other abbreviations of --exclude, reads `build` as a target. git keeps build/ and cleans the rest, so the result is an under-taint. This already happens at HEAD: it gives [('untrackedtree', '/w/p/build')].
- `-n ... --no-dry-run` counts as a dry run, but git's last flag wins.

Purpose: stop false "stale" labels after a harmless `git clean --dry`.
Output: a change of about one line in bash.py, tests in tests/engine (test_bash.py, test_redteam.py), one Follow-ups line, and one commit.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@/Users/keelthebananapeel/unrm-b/CLAUDE.md
@/Users/keelthebananapeel/unrm-b/HANDOFF.md
@/Users/keelthebananapeel/unrm-b/.planning/STATE.md
@/Users/keelthebananapeel/unrm-b/src/unrm/engine/bash.py
@/Users/keelthebananapeel/unrm-b/tests/engine/test_bash.py
@/Users/keelthebananapeel/unrm-b/tests/engine/test_redteam.py

Ground rules for this item (CLAUDE.md 1-8): ~/.claude is read-only. Use only synthetic fixtures, never real log content. No network. Never push. Work only in /Users/keelthebananapeel/unrm-b on branch fix/bugs-8-22, never in /Users/keelthebananapeel/unrm.

Find every edit point by its text, never by a line number. The branch was rebased onto main 1c107ec, which touched bash.py, so line numbers can drift. Search for `def _git_clean` in bash.py, and in that function for the line that returns None for the two full option names. Search for `def test_git_clean_flags` in test_bash.py, and for the `"git clean -i",` and `"git clean -fd sub",` rows in test_redteam.py's parametrize lists. If any of these texts is missing, stop and report it rather than guessing.
</context>

<tasks>

<task type="tracer" tdd="true">
  <name>Task 1: Red tests for git clean abbreviations, then the prefix-match fix in _git_clean</name>
  <files>tests/engine/test_bash.py, tests/engine/test_redteam.py, src/unrm/engine/bash.py</files>
  <read_first>src/unrm/engine/bash.py (`_git_clean` and its two callers: the `clean` branch of `_git_repo_wide`, and `elif sub == "clean"` in parse()), tests/engine/test_bash.py (`test_git_clean_flags` and the `ops` helper with CWD "/w/p"), tests/engine/test_redteam.py (`test_git_worktree_rewrites_untrack_repo_files` and `test_cd_and_read_only_dir_operands_do_not_taint` parametrize lists)</read_first>
  <behavior>
    - test_bash.py, new function `test_git_clean_abbreviations`, placed right after `test_git_clean_flags`. Each of these gives `ops(cmd) == []`: "git clean --dry -fdx", "git clean --dry-r -fd", "git clean --dr src", "git clean --d -fd", "git clean --inter -fd", "git clean --i src". Each of these gives `ops(cmd) == [("tree", "/w/p", "clean")]`: "git clean --no-dry -fd", "git clean --no-inter -fd", "git clean --f -d", "git clean -fd --q", "git clean --n -fd", "git clean -fd --dry-run-x". Pass `cmd` as the assert message, the way test_git_clean_flags does. Add one short comment line above each loop. Above the first: git takes any unique prefix of a long option. Above the second: negations, other options and non-prefixes still clean.
    - test_redteam.py, `test_cd_and_read_only_dir_operands_do_not_taint` list: add "git clean --dry -fdx" and "git clean --inter -fd" after the existing "git clean -i" row. src/e.py must stay EXACT, end to end through scan().
    - test_redteam.py, `test_git_worktree_rewrites_untrack_repo_files` list: add "git clean --no-dry -fd" after "git clean -fd sub". sub/d.txt must be UNKNOWN and stale_by.command must equal the command. This guards the safety direction end to end and already passes at HEAD.
    - RED at HEAD: test_git_clean_abbreviations fails on its first case, and both new do_not_taint rows fail. The --no-dry row passes.
  </behavior>
  <action>
    Step 1 (RED): add the test function and the three parametrize rows from the behavior block. Use the same plain-loop style as `test_git_clean_flags` and no new helpers or fixtures. Run the verify command and confirm that `test_git_clean_abbreviations` and the two new `test_cd_and_read_only_dir_operands_do_not_taint` cases fail and that nothing else fails. Record the red output for the SUMMARY.

    Step 2 (GREEN): in `_git_clean`, change only the check that currently returns None for exactly `--dry-run` or `--interactive`. It must return None when the word `a` starts with `--` and either full option name, `--dry-run` or `--interactive`, starts with `a`. The full name is the receiver of startswith and the user's word is the argument. Reversing them would make `--dry-run-x` and other longer junk count as dry runs, and the test catches that. The bare `--` separator already returns on the line above, so it never reaches this check. The `--` start requirement keeps a lone `-` out. Keep the check where it is, before the `--exclude`/`--pathspec-from-file` value skip and the generic `--` continue. Add one why-comment on that line, saying git accepts any unique prefix (`--dry`, `--inter`) and that `--no-dry` is a real run. Leave the docstring and both callers unchanged, and add no new helper, constant or option table. Do not change the handling of `--exclude` abbreviations (see objective: out of scope, recorded in Task 2).

    Step 3: re-run the verify command. All selected tests pass: the 24 at HEAD plus 4 new (1 function and 3 parametrize rows), 28 in total.
  </action>
  <verify>
    <automated>uv run pytest -q tests/engine/test_bash.py tests/engine/test_redteam.py -k "git_clean or do_not_taint or untrack_repo"</automated>
    <automated>grep -c "def test_git_clean_abbreviations" tests/engine/test_bash.py   [HEAD=0 EXPECT==1]</automated>
  </verify>
  <done>Red was seen before the fix: test_git_clean_abbreviations failed, and so did the two new do_not_taint rows. After the change the selector reports 28 passed and 0 failed. The bash.py diff is the single check line plus its comment.</done>
</task>

<task type="auto">
  <name>Task 2: Record the out-of-scope neighbours, run the four gates, one commit</name>
  <files>docs/review/fix-plan.md</files>
  <read_first>docs/review/fix-plan.md (the last section, "## Follow-ups found while planning Phase 2". Append only and anchor on that heading. Item 261216-cik edits this section later in the batch.)</read_first>
  <action>
    Append exactly one bullet at the end of the "Follow-ups found while planning Phase 2" list, per HANDOFF "Workflow per item" step 6. Item 19 has no RT box. The bullet must say, in plain words, that `git clean -fd --excl build` (any abbreviation of `--exclude`) reads the pattern as a target, so only build/ is tainted while git cleans the rest of the cwd (an under-taint). It must say that a later `--no-dry-run` or `--no-interactive` after `-n`/`-i` is still read as a dry run, although git's last flag wins. It must say both were found while planning item 19 and are left for A to decide. Edit nothing else in the file.

    Then run the four gates as separate commands, from /Users/keelthebananapeel/unrm-b, and make sure all pass: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`. If ruff format flags the new test lines, run `uv run ruff format tests/engine/test_bash.py tests/engine/test_redteam.py` and re-check.

    Make one commit on fix/bugs-8-22 with exactly the four files in files_modified, plus this item's .planning files if the quick-batch workflow commits them with the item. Subject: `fix(bash): git clean --dry/--inter abbreviations are dry or interactive runs (item 19)`. In a short body, say that git takes any unique prefix of a long option, that `--no-dry` and other prefixes still taint, and that the abbreviated --exclude gap is recorded under Follow-ups. End the message with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Do not push.
  </action>
  <verify>
    <automated>uv run pytest -q</automated>
    <automated>uv run ruff check .</automated>
    <automated>uv run ruff format --check .</automated>
    <automated>uv run mypy src</automated>
    <automated>grep -c -- "--excl build" docs/review/fix-plan.md   [HEAD=0 EXPECT==1]</automated>
  </verify>
  <done>All four gates pass. fix-plan.md has one new Follow-ups bullet and no other change. `git log -1` shows the item-19 commit with the Co-Authored-By trailer. Nothing is pushed.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| transcript Bash command text -> bash.parse() | The command string comes from a log, so it is untrusted, and the parser decides whether files keep their EXACT label |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261216-cig-01 | Tampering (integrity of labels) | `_git_clean` prefix check | medium | mitigate | A real clean must not read as a dry run. Only words that start with `--` and are a prefix of the full option name count. test_git_clean_abbreviations asserts that `--no-dry`, `--no-inter`, `--n`, `--f`, `--q` and `--dry-run-x` still taint, and test_redteam's `--no-dry` row checks this end to end |
| T-261216-cig-02 | Tampering (integrity of labels) | `--exclude` abbreviations, and a last `--no-dry-run` | low | accept | Already true at HEAD and outside item 19's approved scope. Recorded under fix-plan.md Follow-ups for A. The effect is a missing stale_by on files git removed; no restore data is lost |
| T-261216-cig-SC | Tampering | package installs | low | accept | No package is installed or added by this plan |
</threat_model>

<verification>
- RED before GREEN was seen and recorded (Task 1, step 1).
- `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy src` all pass.
- The diff touches only the four files_modified paths. bash.py changes by about one line.
</verification>

<success_criteria>
- `git clean` with any prefix of --dry-run or --interactive produces no ops, and files stay EXACT.
- Negations, other options and non-prefixes keep their current tainting result.
- One commit, with the trailer and no push.
</success_criteria>

<output>
Create `.planning/quick/261216-cig-item-19-a-gave-the-go-ahead-git-clean-in-src-unrm-engine-bas/261216-cig-SUMMARY.md` when done
</output>

## Coordinator addendum: Task 3 (window A's request, 2026-12-16)

After Task 2's commit, make ONE more small commit in the same `_git_clean` area of src/unrm/engine/bash.py that fixes both under-taints listed under Follow-ups (and drop those two Follow-ups lines in the same commit):
- `git clean -fd --excl build` must taint the whole cwd tree (an abbreviated --exclude is an option, never a target).
- `git clean -n -fd --no-dry-run` must taint (the last dry-run/no-dry-run flag wins).
Add a red test row for each first (tests/engine/test_redteam.py or test_bash.py, next to Task 1's rows), and watch it go red, then green. Keep it small. Safe fallback if git's parsing gets hairy: any `--no-*` or abbreviated long option that isn't fully understood counts as a real clean and taints the whole cwd tree. Never make a case taint less than today, except the proven dry-run/interactive prefixes from Task 1. Same gates; commit subject mentions "item 19 follow-up"; Co-Authored-By trailer.
