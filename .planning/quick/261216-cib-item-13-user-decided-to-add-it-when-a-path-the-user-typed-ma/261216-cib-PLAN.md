---
phase: quick-261216-cib
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - src/unrm/cli/commands.py
  - tests/cli/test_finding.py
  - docs/review/fix-plan.md
autonomous: true
requirements:
  - handoff-item-13

must_haves:
  truths:
    - "Logs keyed through a symlinked folder (link -> real): `show <disk>/real/x` finds the `link/x` record, and `restore <disk>/real/src --dry-run` plans exactly link/src/a.py and link/src/b.py (not link/mysrc/c.py, not other/src/d.py). At HEAD both fail with 'no file in the logs matches'"
    - "From the physical folder (cwd = real, PWD = real), `restore x --dry-run` picks only link/x. At HEAD it fails with '2 files match x' because the suffix fallback also sees other/x. This shows the realpath step runs before the unique-suffix fallback"
    - "A deleted file inside a symlinked folder that still exists is found by its real path (fixture file x is missing on disk), because os.path.realpath is non-strict and resolves the part of the key that exists on disk"
    - "Realpath work is bounded: it runs only when the direct match found nothing and the arg has no glob, and only on log keys that have a path component named like the arg's last component. With the fake index, `restore /nowhere/a.py` resolves /w/proj/src/a.py and no other /w/ key, and a direct match (`restore /w/proj/src`) resolves no key under /w/proj/src/"
    - "A real path that names no logged file still exits 1 with 'no file in the logs matches'. Log keys whose folders are gone never match, and existing no-match, suffix and glob tests stay green"
    - "Full pytest, ruff check, ruff format --check and mypy src pass, in one commit ending with the Co-Authored-By line, not pushed"
  artifacts:
    - path: src/unrm/cli/commands.py
      provides: "_real_matches(files, arg): records whose key (cut at the component named like the arg's last part) has the same realpath as the arg, compared with group_key. _lookup calls it after the direct match and before the suffix fallback"
    - path: tests/cli/test_finding.py
      provides: "test_real_path_* tests: real-engine tests on the existing `linked` symlink fixture (posix_only) plus one fake-engine realpath-spy test for the bound"
    - path: docs/review/fix-plan.md
      provides: "One '- Item 13: ...' line under 'Follow-ups found while planning Phase 2', naming what is fixed and the two known limits"
  key_links:
    - from: src/unrm/cli/commands.py
      to: src/unrm/cli/commands.py
      via: "_lookup -> _real_matches -> _suffix_root(r.path, last component) + os.path.realpath + group_key"
    - from: src/unrm/cli/commands.py
      to: src/unrm/engine/paths.py
      via: "group_key folds both realpaths the way the engine folds keys (case/NFC on darwin and win32)"
---

<objective>
HANDOFF item 13 (the user decided to add it): when a path the user typed matches no log key, compare os.path.realpath(arg) with the realpath of each candidate log key, before the unique-suffix fallback in `_lookup` (src/unrm/cli/commands.py). This lets a real path find files whose logs recorded a symlinked-folder path.

Purpose: today only the suffix fallback can find such a file. It fails for absolute real paths ("no file in the logs matches"). It is also ambiguous when the same name was logged elsewhere ("2 files match x").
Output: one helper plus one call site in commands.py, posix-only tests in tests/cli/test_finding.py, and one Follow-ups line in docs/review/fix-plan.md. One commit.

Choice made here (planner discretion), recorded so the executor does not undo it. The item says to compare with "the realpath of each log key that still exists on disk". Use non-strict os.path.realpath (the default): it lstats and readlinks only the components that exist, then appends the rest. A key whose symlinked folder still exists therefore resolves even when the file itself was deleted, which is unrm's main use case. The `linked` fixture's file x is missing on disk (the existing in-place test plans `create`). A key whose folders are gone resolves to itself and cannot equal the arg's realpath, because the direct match would already have found that path. Do NOT add an os.path.lexists gate or strict=True: either would drop deleted files.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@./CLAUDE.md
@./HANDOFF.md
@.planning/STATE.md
@src/unrm/cli/commands.py
@tests/cli/test_finding.py

Ground rules to honour (CLAUDE.md 1-8): ~/.claude is read-only; tests use fixture trees only (tests/fixturegen.py Tree), never real logs; no network; never push; no installs. Log keys are untrusted paths: resolving them is a read-only lstat/readlink (os.path.realpath), never a write. The engine already lstats every key (src/unrm/engine/core.py line 89, os.path.lexists), so this adds no new kind of I/O.

Code facts the executor needs (all in src/unrm/cli/commands.py at HEAD d4d19b1):
- Imports already present: os, posixpath, group_key (from unrm.engine.paths). Do not add imports. contextlib is NOT imported, so use try/except.
- `_keys(arg)` already includes canon(os.path.realpath(arg)) via safety.user_paths, so the arg side is already resolved. What is missing is resolving the KEY side.
- `_suffix_root(path, arg)` (line 260) returns the shallowest prefix of path whose last components are arg (whole components), else None. Reuse it as the cheap filter, with the arg's last component.
- `_lookup(index, arg, project)` (line 451): it filters by --project, then direct-matches with _matcher and returns if anything matched or the arg is a glob, then runs the suffix fallback. Callers: `_find_one` (show), `_restore_select` (restore, which also calls `_lookup(index, p)` without project when the project-filtered lookup is empty). Both get the new step through `_lookup`, so no caller changes.

Probe at HEAD (temporary test, already deleted) using the `linked` fixture:
- show <disk>/real/x gives exit 1, "no file in the logs matches ...".
- restore <disk>/real/src --dry-run gives exit 1, "no file in the logs matches ...".
- restore x --dry-run with cwd = PWD = <disk>/real gives exit 1, "2 files match x; be more specific".

Batch note: the items run sequentially on one checkout. Sibling 261216-cie edits `_glob` in the same file, and 261216-cik edits fix-plan.md Follow-ups. Neither touches `_lookup` or `_suffix_root`, so there is no dependency. Locate code by name, not by line number: earlier siblings may have shifted lines.
</context>

<tasks>

<task type="auto" tdd="true">
  <name>Task 1: RED - real-path tests on the symlinked fixture plus a bound test</name>
  <files>tests/cli/test_finding.py</files>
  <behavior>
    - test_real_path_matches_symlinked_key (posix_only, `linked` fixture, parametrized over the names "real/x" -> ["x"] and "real/src" -> ["src/a.py", "src/b.py"]): `restore <t.disk/name> --dry-run --json` exits 0 and paths_of equals the `{key}/...` paths. RED at HEAD.
    - test_real_path_show_and_from_physical_cwd (posix_only, `linked`): `show <t.disk>/real/x --json` exits 0 with JSON "path" == f"{key}/x". Then chdir to t.disk/"real" and set PWD to the same: `restore x --dry-run --json` exits 0 and paths_of == [f"{key}/x"]. RED at HEAD (the second part is "2 files match x").
    - test_real_path_without_log_key (posix_only, `linked`): `show <t.disk>/real/nope` exits 1 and "no file in the logs matches" is in r.stderr. A guard: it passes at HEAD and must stay green.
    - test_real_path_resolves_only_candidates (posix_only, `fake` fixture): spy on os.path.realpath (monkeypatch.setattr(os.path, "realpath", spy)); the spy records os.fspath of the first argument and returns the original's result. (a) `restore /nowhere/a.py --dry-run` exits 1, and the set of recorded paths starting with "/w/" == {"/w/proj/src/a.py"}. (b) Clear the record, then `restore /w/proj/src --dry-run --json` exits 0, and no recorded path starts with "/w/proj/src/" (a direct match resolves no key). RED at HEAD in part (a), because no /w/ key is resolved yet.
  </behavior>
  <action>
Per HANDOFF "Workflow per item" step 2 (test goes red first). Add the four tests above to tests/cli/test_finding.py. Follow the file's existing style: the module-level `run`, `paths_of` and `posix_only` helpers, `t, key = linked`, and monkeypatch for chdir/setenv("PWD", ...).

Put the three `linked` tests at the end of the "--- 15" section, under a new comment header "# --- 13: a real path finds keys logged through a symlinked folder ---". Put the spy test at the end of the fake-engine section (after test_project_case_follows_engine). Add `import os` at the top if the file lacks it.

Build arguments from t.disk at runtime. The parametrize values are the relative names ("real/x", "real/src"), and the test joins them with t.disk, because tmp paths are not known at collection time. Do not change the `linked` or `fake` fixtures or any existing test.

Use only fixture paths: no real log content, nothing under ~/.claude.

Run the selection and confirm it is red: 4 failed (the 2 parametrized cases, the show/cwd test and the spy test) and 1 passed (the no-key guard). Do not commit yet: HANDOFF wants one commit per item, made in Task 2.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q tests/cli/test_finding.py -k real_path; test $? -eq 1</automated>
    <!-- baselines: real_path selection pytest exit [HEAD=5 EXPECT=1] (0 selected at HEAD; after this task "4 failed, 1 passed") -->

  </verify>
  <done>The five real_path test items exist. The selection reports exactly 4 failed and 1 passed, and each failure is the expected missing match (exit 1 / "no file in the logs matches" / "2 files match x" / the empty spy set), not an error in the test. All other tests in tests/cli/test_finding.py still pass.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 2: GREEN - realpath fallback in _lookup, Follow-ups line, gates, one commit</name>
  <files>src/unrm/cli/commands.py, docs/review/fix-plan.md</files>
  <behavior>
    - All five real_path tests pass, with no change to the tests from Task 1.
    - Every existing test stays green (suffix rules, suffix ambiguity, no-match hints, glob rules, the symlinked-cwd tests).
  </behavior>
  <action>
Implements HANDOFF item 13 in src/unrm/cli/commands.py.

1) Add `_real_matches(files: list[FileRecord], arg: str) -> list[FileRecord]` directly below `_suffix_root`, with a one-line docstring: records whose key, cut at the shallowest component named like the arg's last component, has the arg's realpath. Steps:
   - Resolve the arg with os.path.realpath(arg) inside try/except (OSError, ValueError). ValueError covers an embedded NUL, the same as safety.user_paths. On error return an empty list.
   - name = the last component of posixpath.normpath(arg.replace(os.sep, "/")).
   - For each record, root = _suffix_root(r.path, name). Skip it when root is None or os.path.isabs(root) is false. The isabs check keeps a foreign key like "C:/x" on POSIX from being resolved against the cwd.
   - Resolve each distinct root once (a local dict cache, so a folder arg costs one realpath per folder, not per file), with the same try/except. Keep the record when group_key(resolved root) == group_key(resolved arg).
   - Use plain non-strict os.path.realpath (see the objective: deleted files in an existing symlinked folder must match). No lexists check, no strict=True, and no writes of any kind (log keys are untrusted; realpath only lstats/readlinks).
   - Add one shortcut comment above the filter in the ponytail form: "shortcut: only keys with a component named like the arg's last one (same case) are resolved; widen if a renamed symlinked file or a differently cased path must match".

2) In `_lookup`, between the existing `if recs or _has_glob(arg): return recs, False` and the suffix `roots = ...` block: call _real_matches(files, arg) on the already project-filtered `files`, and return (those records, False) when it found any. Not ambiguous: a folder arg legitimately yields many files, and show's _find_one already reports 2+ records as "N files match". Extend the `_lookup` docstring to give the new order: direct matches, else (non-glob only) keys with the arg's realpath (logged through a symlinked folder), else the suffix fallback. Do not touch _matcher, _keys, _suffix_root, _find_one, _restore_select or safety.py.

3) docs/review/fix-plan.md, per HANDOFF step 6 (item 13 has no RT box): append one line at the end of "## Follow-ups found while planning Phase 2". It starts with "- Item 13:" and says that a real path the user types now also finds files logged through a symlinked folder (realpath fallback in commands._lookup, before the suffix fallback). It also names the two limits that are not covered: a symlinked file whose name differs from its target, and a last component typed in a different case.

4) Run the four gates as separate commands (HANDOFF step 4); all must pass. Then make one commit on fix/bugs-8-22 that adds only src/unrm/cli/commands.py, tests/cli/test_finding.py and docs/review/fix-plan.md (no `git add -A`; .planning/ is the orchestrator's). Subject: "fix(cli): a real path finds files logged through a symlinked folder (item 13)". The message must end with the line "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>". Do not push.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q tests/cli/test_finding.py -k real_path && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy src && test "$(grep -cE '^[^#]*_real_matches' src/unrm/cli/commands.py)" -ge 2 && test "$(grep -c '^- Item 13' docs/review/fix-plan.md)" -eq 1 && SUBJ="$(git log -1 --format=%s)" && [[ "$SUBJ" == *"(item 13)" ]] && MSG="$(git log -1 --format=%B)" && [[ "$MSG" == *"Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" ]]</automated>
    <!-- baselines: _real_matches non-comment lines [HEAD=0 EXPECT>=2]; '^- Item 13' in fix-plan.md [HEAD=0 EXPECT=1]; HEAD subject ends "(item 13)" [HEAD=no ("... (bug 1)") EXPECT=yes]; trailer [HEAD=yes EXPECT=yes, meaningful only with the subject check]; real_path selection passed [HEAD=0 EXPECT=5] -->

  </verify>
  <done>The real_path selection is 5 passed. Full pytest, ruff check, ruff format --check and mypy src are all green. commands.py defines and calls _real_matches, and _lookup runs it after the direct match and before the suffix fallback. fix-plan.md has exactly one "- Item 13:" Follow-ups line. One new commit with only the three files, ending with the Co-Authored-By line, not pushed.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| transcript -> CLI lookup | Log keys come from transcripts and are untrusted paths; this change resolves some of them on the local filesystem |
| user arg -> CLI lookup | The typed path (may contain NUL or odd forms) is resolved with realpath, as safety.user_paths already does |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261216-cib-01 | Tampering | _real_matches on untrusted keys | medium | mitigate | Only os.path.realpath (lstat/readlink) touches keys; no open, write, mkdir or touch. The matched record goes through the unchanged restore safety layer (output-root containment, --in-place project checks in safety._in_place_target), so matching can't open a new write path |
| T-261216-cib-02 | Denial of service | _real_matches cost on large indexes | low | mitigate | Runs only after the direct match found nothing and only for non-glob args; only keys with a component named like the arg's last one are resolved, each distinct root once (dict cache); the spy test pins the bound |
| T-261216-cib-03 | Spoofing | foreign or relative-looking keys (e.g. "C:/x" on POSIX) | low | mitigate | os.path.isabs(root) filter, so such keys are never resolved against the cwd and can't alias the typed path |
| T-261216-cib-04 | Denial of service | symlink loops, NUL, lone surrogates | low | mitigate | try/except (OSError, ValueError) around every realpath; canon already rejects NUL and surrogate keys; non-strict realpath does not raise on loops |
| T-261216-cib-05 | Information disclosure | automount or network paths in keys (e.g. /net/host/...) | low | accept | The engine already lstats every key (core.py os.path.lexists), so the exposure is unchanged; the candidate filter only narrows it |
| T-261216-cib-SC | Tampering | npm/pip/cargo installs | low | accept | No package installs in this plan |
</threat_model>

<verification>
- Red then green: Task 1's selection is 4 failed and 1 passed; after Task 2 it is 5 passed.
- Gates: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, all green.
- `git show --stat HEAD` lists only src/unrm/cli/commands.py, tests/cli/test_finding.py, docs/review/fix-plan.md; nothing pushed.
</verification>

<success_criteria>
- A real path finds files logged through a symlinked folder, for a file (even a deleted one) and for a folder, and from the physical cwd it beats the ambiguous suffix fallback.
- The realpath step runs only after the direct match fails, on basename-filtered absolute keys, read-only.
- No regressions; one commit per HANDOFF; tests skip on Windows.
</success_criteria>

<output>
Create `.planning/quick/261216-cib-item-13-user-decided-to-add-it-when-a-path-the-user-typed-ma/261216-cib-SUMMARY.md` when done
</output>
