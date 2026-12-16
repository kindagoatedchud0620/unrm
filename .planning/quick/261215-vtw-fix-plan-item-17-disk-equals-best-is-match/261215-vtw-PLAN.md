---
phase: quick-261215-vtw
plan: 01
type: execute
wave: 2
depends_on: ["261215-vtv"]
files_modified:
  - src/unrm/engine/core.py
  - src/unrm/engine/api.py
  - src/unrm/cli/text.py
  - src/unrm/cli/commands.py
  - src/unrm/tui/app.py
  - tests/engine/test_readonly_and_reports.py
  - tests/cli/test_commands.py
  - tests/tui/test_app.py
autonomous: true

must_haves:
  truths:
    - "A file on disk whose bytes equal its best version (the newest confirmed EXACT one) has disk status `match`, even when an unknown write (stale_by), a logged rm/mv (removed), or a partial read came after best. On the bash_sed_i fixture with s.txt reset to \"foo\\n\", `unrm list --json` gives `disk: \"match\"`, `stale: true`. At HEAD 995e459 it gives `changed`"
    - "`changed` now means: on disk, and not byte-equal to an EXACT best (bytes differ, best is partial or absent, or the file is unreadable, over 50 MB, or not a regular file). `missing` is unchanged"
    - "For any index, the number of records with disk `match` equals verify.exact + verify.stale_match. verify.stale_match counts files whose newest confirmed version is not exact (unknown, partial or absent) and whose disk status is MATCH. checked, exact, percent and by_source are unchanged"
    - "`list`, `show` and the TUI file table show `match (stale)` when disk is MATCH and the record has stale_by. Other statuses and non-stale matches show the plain enum value. JSON keeps `disk` as the plain enum value plus the existing `stale` and `stale_by` keys"
    - "Restore, --in-place, --force and --dry-run behave exactly as before: no restore code reads FileRecord.disk, and src/unrm/cli/safety.py is untouched"
    - "pytest (477 at HEAD 995e459 plus 5 new tests, plus whatever 261215-vtv adds), ruff check, ruff format --check and mypy src all pass. Everything lands in one atomic commit"
  artifacts:
    - path: src/unrm/engine/core.py
      provides: "_disk(path, best): MATCH when best is EXACT and the disk bytes equal best.content. verify() derives stale_match from rec.disk"
    - path: src/unrm/engine/api.py
      provides: "Comment-only updates to DiskStatus.MATCH/CHANGED and VerifyReport.stale_match that state the new meaning. No signature or field changes"
    - path: src/unrm/cli/text.py
      provides: "disk_label(rec) -> str, shared by the CLI and TUI"
    - path: src/unrm/cli/commands.py
      provides: "list/missing rows and the show header use disk_label. _file_json is unchanged"
    - path: src/unrm/tui/app.py
      provides: "File-table status cell uses disk_label. The filter and sort still use the enum. One help line for \"match (stale)\""
    - path: tests/engine/test_readonly_and_reports.py
      provides: "test_disk_equal_to_best_is_match (2 params: stale, removed-then-back) with the list/verify count invariant"
    - path: tests/cli/test_commands.py
      provides: "test_disk_equal_to_best_json_says_match (real engine on a fixture) and test_stale_match_status_label (fake engine)"
    - path: tests/tui/test_app.py
      provides: "test_stale_match_status_shown"
  key_links:
    - from: src/unrm/engine/core.py
      to: src/unrm/engine/core.py
      via: "_record calls _disk(log.display, best). verify() reads rec.disk for stale_match, so the list match count and exact + stale_match agree by construction"
    - from: src/unrm/cli/text.py
      to: src/unrm/cli/commands.py
      via: "disk_label(rec) in _print_files (list, missing) and in the show_cmd header line"
    - from: src/unrm/cli/text.py
      to: src/unrm/tui/app.py
      via: "disk_label(r) in UnrmApp.refresh_files. visible_files still filters on r.disk.value and sorts on STATUS_ORDER[r.disk]"
---

<objective>
Fix-plan item 17 (source FT#2 in docs/review/field-test.md). `list` shows `changed` for files whose bytes on disk equal the best exact version, while `verify` counts the same files as "still equal". On the real logs, 308 files showed `changed` and verify counted 307 as still equal.

Cause, read at HEAD 995e459: core._disk returns CHANGED unless the newest confirmed version is best, so any later UNKNOWN (stale), ABSENT (logged rm/mv) or PARTIAL version forces `changed` without looking at the disk. verify's stale_match does compare the disk, but only when the newest version is UNKNOWN. So the two disagree, and they also differ from each other on removed or partial tails. That probably explains the gap of 1 in FT#2 (an inference; not traced on real logs).

Reproduced in planning on synthetic fixtures under the session scratchpad only:
- bash_sed_i with s.txt reset to "foo\n": `list` gives status `changed` and best `exact (stale)`. `list --json` gives `disk: "changed"`, `stale: true`. `verify` prints "nothing to verify (1 files missing/changed)" and also "still equal ... : 1". It contradicts itself.
- stale_then_rewritten with k.txt put back as "keep\n" (Write, then a logged rm, then the file back on disk with the same bytes): `changed`, and verify stale_match 0.
- No existing fixture scenario flips. A probe over every SCENARIOS entry found no record that is CHANGED while disk == EXACT best, so no expected.json changes.

Decision: what `match` means from now on (it applies the fix-plan decision for item 17):
- `match` = the path is a regular, readable file on disk (≤ 50 MB, the existing DISK_CAP), `best` is EXACT, and the disk bytes equal best's bytes. Events after best (unknown writes, logged removals, partial reads, unconfirmed tool calls) don't change this, because the disk bytes are what they are.
- disk == best versus disk == last state: when the newest confirmed version is EXACT it IS best (best is the newest confirmed EXACT), so "equals the last state" is a special case of "equals best". When the newest state isn't exact there are no last-state bytes to compare. So there is no "either": the rule is disk == best.
- `changed` = on disk but not `match`. `missing` is unchanged.
- Display: `match (stale)` when disk is MATCH and rec.stale_by is set, in list, show and the TUI. The suffix goes only on `match`. `changed` already says "don't trust the disk", and the best column already says `exact (stale)`. JSON stays `disk: "match"` and `stale: true` (keys unchanged; 261215-vty owns the JSON shape).
- verify: `exact` counts files whose newest confirmed version is EXACT and equal to disk (unchanged). `stale_match` counts files whose newest confirmed version is not EXACT but whose disk status is MATCH. It widens from "newest is UNKNOWN" to "newest is unknown, partial or absent". Invariant: list's match count == exact + stale_match. Binary, unreadable and over-cap files are never `match`, and verify skips them. verify's existing wording ("still equal to the last exact version though later changes are unknown") stays true: a file that is back after a logged rm, or one with a partial tail, also had changes unrm can't see. Leave that text and the "nothing to verify (N files missing/changed)" line alone; N now excludes stale matches, which is the point.
- Consequences to accept: a file that was removed in the logs but is back with best's bytes shows `match` while show still prints "removed by ...". Both are true. The TUI "changed" filter no longer lists stale-but-equal files.

A scratch prototype of exactly this plan (a copy of src/tests outside the repo): all 5 new tests fail at HEAD for the stated reasons and pass after. 477 passed, ruff check/format clean, mypy clean. The source diff was about 25 lines across core.py, text.py, commands.py and app.py. mypy caught one thing that the action below already covers: put the EXACT check inside the same `if` as `best is not None`, not in a separate boolean variable.

Docs that become wrong. Do NOT edit them in this plan; Phase 5 re-measures docs and claims. List them in the SUMMARY:
- docs/design.md §2.7 "Disk status" (~line 104): "MATCH if the bytes equal best.content and the last version is EXACT". The "and the last version is EXACT" part is now false.
- docs/review/fix-plan.md real-log notes "match 405" (~line 31) and "410 match" (~line 44): the `list` match count on real logs will rise by roughly the FT#2 stale-but-equal count (~300). verify's checked/exact are unchanged.
- docs/review/field-test.md FT#2 row: now fixed.
- README.md: the verify numbers (575 checked, 99.5%) are unaffected, because checked/exact don't change. The label table (~line 106) has no `match (stale)` row; Phase 5 may add one.

Purpose: a user must be able to trust `match`, and list and verify must never contradict each other.
Output: engine and display changes, 5 new tests, one atomic commit.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@/Users/keelthebananapeel/unrm/CLAUDE.md
@/Users/keelthebananapeel/unrm/src/unrm/engine/api.py
@/Users/keelthebananapeel/unrm/src/unrm/engine/core.py
@/Users/keelthebananapeel/unrm/src/unrm/cli/text.py
@/Users/keelthebananapeel/unrm/src/unrm/cli/commands.py
@/Users/keelthebananapeel/unrm/src/unrm/tui/app.py
@/Users/keelthebananapeel/unrm/tests/engine/test_readonly_and_reports.py
@/Users/keelthebananapeel/unrm/tests/cli/test_commands.py
@/Users/keelthebananapeel/unrm/tests/cli/fakes.py
@/Users/keelthebananapeel/unrm/tests/tui/test_app.py
@/Users/keelthebananapeel/unrm/tests/tui/fakes.py
@/Users/keelthebananapeel/unrm/tests/conftest.py
@/Users/keelthebananapeel/unrm/tests/fixtures/build.py

Ground rules for the executor (CLAUDE.md, non-negotiable):
- Never read, write or touch anything under ~/.claude. Tests build synthetic trees in tmp_path. Never run unrm against the real logs in this plan.
- Use synthetic data only. No network. Install nothing. Do not push.

Run every command from the repository root of the working tree you are executing in. 261215-vtv (matching) lands first and edits src/unrm/cli/commands.py and probably tests/cli/test_commands.py, so find code by its content, not by line numbers. The line numbers below are from HEAD 995e459. Keep your CLI edits to the disk display. 261215-vtx (list/missing/show output) and 261215-vty (JSON errors/version/messages) come after you and own everything else in those commands.

Every consumer of DiskStatus / FileRecord.disk at HEAD (checked with grep over src, tests and scripts):
- core.py: `_record` passes `_disk(log.display, versions, best)` (~142). `_disk` (~161-167) uses `_last_confirmed`, which verify also uses, so keep it. verify (~288-321): MISSING skip, binary skip, then the "newest is not EXACT" branch (~299-307). That branch holds a nested block that re-reads the disk only when the newest is UNKNOWN, then the skipped counter and `continue`.
- api.py: DiskStatus (~44-47) comments; VerifyReport.stale_match comment (~142). The module is the frozen API: comments only, no signature or field change.
- commands.py: `_file_json` `"disk": rec.disk.value` (~224, JSON: keep). `_select` `r.disk == DiskStatus.MISSING` (~243, keep). `_print_files` status cell `r.disk.value,` (~264, change). show_cmd header f-string with `{rec.disk.value}` (~433, change). verify_cmd "nothing to verify" count `r.disk != DiskStatus.MATCH` (~707, keep). The text import block is at ~26-36. `_best_label = best_label` (~208) is an alias; call disk_label directly.
- text.py: imports `FileRecord, Version` from unrm.engine.api (~11). `best_label` (~56-63) is the model for the new helper.
- tui/app.py: text import block (~18-27). HELP text line `"exact (stale)" = ...` (~49). `visible_files` filter `r.disk.value == self.filter` (~257, keep) and sort `STATUS_ORDER[r.disk]` (~262, keep). `refresh_files` row `mark, r.disk.value, best, ...` (~273, change).
- safety.py and the restore paths in commands.py never read FileRecord.disk. --in-place checks the filesystem itself. So restore behavior cannot change from this plan. Gate it anyway.
- scripts/bench.py counts r.disk.value: no change needed (its real-log numbers shift; see Docs).
- Tests: tests/cli/fakes.py `record(path, versions, disk=MISSING)`. tests/tui/fakes.py `record(path, disk, day)` and `make_index()`: "/proj/src/app.py" is MATCH, "/proj/README.md" is CHANGED, and versions[2] is unconfirmed. tests/conftest.py fixture `fixture_tree(name)` returns a built Tree. Use `tree.claude` as --claude-dir.
- Fixtures: `bash_sed_i` writes s.txt "foo\n", then an untracked `sed -i` with the disk at "bar\n" (best exact "foo\n", stale_by Bash (untracked write)). `stale_then_rewritten` holds k.txt: Write "keep\n", then `rm k.txt` (logged removal, not stale), missing on disk.
</context>

<tasks>

<task type="tracer" tdd="true">
  <name>Task 1: Disk equal to best is MATCH, end to end from engine to `list --json` and verify counts (RED, then GREEN)</name>
  <files>tests/engine/test_readonly_and_reports.py, tests/cli/test_commands.py, src/unrm/engine/core.py, src/unrm/engine/api.py</files>
  <read_first>src/unrm/engine/core.py (_disk_equals, _record, _last_confirmed, _disk, verify), src/unrm/engine/api.py (DiskStatus, FileRecord.stale_by, VerifyReport), tests/engine/test_readonly_and_reports.py (imports, test_verify_stale_match), tests/cli/test_commands.py (run, js helpers), tests/conftest.py (fixture_tree), tests/fixtures/build.py (bash_sed_i, stale_then_rewritten)</read_first>
  <behavior>
    - test_disk_equal_to_best_is_match(name, file, data, stale, tmp_path), in tests/engine/test_readonly_and_reports.py, placed right after test_verify_stale_match. Parametrize over ("name", "file", "data", "stale") with ("bash_sed_i", "s.txt", b"foo\n", True) and ("stale_then_rewritten", "k.txt", b"keep\n", False). t = build(name, tmp_path / name). Find the path among api.scan(t.claude).files whose Path(p).name == file. Write data to that path (it equals the fixture's best bytes: the later sed / rm did not stick). Rescan: idx = api.scan(t.claude), rec = idx.files[path]. Assert rec.disk is api.DiskStatus.MATCH. Assert (rec.stale_by is not None) is stale. rep = api.verify(idx): assert rep.checked == 0 and rep.stale_match == 1. Assert that the number of records in idx with disk MATCH equals rep.exact + rep.stale_match. At HEAD both params fail at the MATCH assert (got CHANGED).
    - test_disk_equal_to_best_json_says_match(fixture_tree), in tests/cli/test_commands.py, placed after test_stale_exact_marked_everywhere. It must NOT use the `env` fixture, which installs the fake engine; this test runs the real engine. t = fixture_tree("bash_sed_i"), args = ("--claude-dir", str(t.claude)). The only file of js(run(*args, "list", "--json"))["files"] has disk "changed". Write b"foo\n" to Path(f["path"]). List again: disk == "match", stale is True, stale_by["source"] == "Bash (untracked write)". js(run(*args, "verify", "--json")) has stale_match == 1, exact == 0 and checked == 0. At HEAD it fails at disk == "match" (got "changed").
  </behavior>
  <action>
RED first. Add the two tests from `<behavior>` (the engine test already has `build`, `api`, `Path` and `pytest` imported. The CLI test file already has `Path`, `run` and `js`). Run the first verify command and confirm RED: exit 1 with exactly 3 failed (two engine params at the MATCH assert, and the CLI test at disk == "match").

GREEN, in src/unrm/engine/core.py (per fix-plan item 17 / FT#2):
1. Change `_disk` to take `(path: str, best: Version | None)`, dropping the versions parameter, and update its only caller in `_record` to `_disk(log.display, best)`. Body: return MISSING when not `_on_disk(path)`. Return MATCH when best is not None and best.quality is Quality.EXACT and `_disk_equals(path, best.content)`, all in ONE `if` condition so mypy narrows best. A separate boolean variable fails mypy with union-attr; the prototype hit this. Otherwise return CHANGED. Add one comment line saying why: later unknown/removed/partial events don't matter, the bytes on disk equal best (staleness is shown from stale_by). Keep `_last_confirmed`, which verify uses.
2. In `verify`, inside the branch for "newest confirmed version missing or not EXACT", delete the nested block that checked for UNKNOWN and re-read the disk against best. Replace it with one statement that adds `rec.disk is DiskStatus.MATCH` to stale_match, with a short trailing comment: the same test list uses, so the list match count == exact + stale_match. Keep the skipped counter line and `continue` exactly as they are. Leave checked/exact/by_source/items logic untouched.

In src/unrm/engine/api.py: comments only (frozen API, no signature or field change). DiskStatus.MATCH: on disk and byte-equal to best (the newest confirmed exact version), even if unknown changes came later (see FileRecord.stale_by). DiskStatus.CHANGED: on disk, but not byte-equal to an exact best (bytes differ, best not exact, or file unreadable). VerifyReport.stale_match: files whose disk is MATCH but whose newest state isn't exact (unknown, partial, removed); exact + stale_match == files with disk MATCH. Keep every line ≤ 100 characters (ruff line-length).

Run `uv run ruff format src tests`, then the verify commands. test_verify_stale_match and test_disk_status_never_opens_special_files must still pass unchanged. No fixture expected.json changes are needed (planning probe: no scenario flips).
  </action>
  <verify>
    <automated>uv run pytest -q tests/engine/test_readonly_and_reports.py tests/cli/test_commands.py -k disk_equal_to_best   # exit status [HEAD=5 EXPECT==0] (HEAD: none collected; tests written, code not: 1 with 3 failed; after: 3 passed)</automated>
    <automated>uv run pytest -q tests/engine   # exit status [HEAD=0 EXPECT==0] (every scenario's expected disk value is unchanged)</automated>
    <automated>n=$(grep -v '^[[:space:]]*#' src/unrm/engine/core.py | grep -c 'stale_match += _disk_equals'); echo "$n"; [ "$n" -eq 0 ]   # UNKNOWN-only disk re-read gone from verify [HEAD=1 EXPECT==0]</automated>
    <automated>n=$(grep -c '_disk(log.display, best)' src/unrm/engine/core.py); echo "$n"; [ "$n" -eq 1 ]   # [HEAD=0 EXPECT==1]</automated>
  </verify>
  <done>A stale or removed-then-back file whose disk bytes equal the EXACT best is MATCH. `list --json` says `disk: "match"`, `stale: true` for the stale one. verify counts it in stale_match, and the list match count equals exact + stale_match. All engine tests pass.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 2: Show "match (stale)" in list, show and the TUI; run all gates; one atomic commit (RED, then GREEN)</name>
  <files>tests/cli/test_commands.py, tests/tui/test_app.py, src/unrm/cli/text.py, src/unrm/cli/commands.py, src/unrm/tui/app.py</files>
  <read_first>src/unrm/cli/text.py (imports, best_label), src/unrm/cli/commands.py (text import block, _print_files, show_cmd header line, _file_json), src/unrm/tui/app.py (text import block, HELP text, visible_files, refresh_files), tests/cli/test_commands.py (_stale helper, test_stale_exact_marked_everywhere), tests/tui/test_app.py (fake fixture, started, test_help), tests/tui/fakes.py (make_index)</read_first>
  <behavior>
    - test_stale_match_status_label(env), in tests/cli/test_commands.py, next to the Task 1 CLI test. p = _stale(eng). Set eng.index.files[p].disk = DiskStatus.MATCH. out = run("list").stdout. Assert "match (stale)" in out. The README.md row (a non-stale MATCH in sample_index) contains "match" and does not contain "(stale)". Assert "match (stale)" in run("show", p).stdout. At HEAD it fails: the status column shows plain "match".
    - test_stale_match_status_shown(fake, monkeypatch), in tests/tui/test_app.py, placed after test_help. index = fakes.make_index(). rec = index.files["/proj/src/app.py"] (MATCH). Set rec.stale_by = rec.versions[2]. monkeypatch.setattr(api, "scan", a lambda taking claude_dir, flt=None, progress=None that returns index). app = UnrmApp(Path("/fake")). Inside app.run_test(): await started(app, pilot), then build {str(row[4]): str(row[1])} over the #files DataTable rows. Assert "/proj/src/app.py" maps to "match (stale)" and "/proj/README.md" maps to "changed". At HEAD it fails ("match" != "match (stale)").
  </behavior>
  <action>
RED first: add both tests from `<behavior>`. Run the first verify command and confirm RED: exit 1, 2 failed.

GREEN (per fix-plan item 17: show "match (stale)" when stale):
1. src/unrm/cli/text.py: add DiskStatus to the existing `from unrm.engine.api import ...` line. Directly after best_label, add `disk_label(rec: FileRecord) -> str`. It returns rec.disk.value, plus " (stale)" when rec.disk is DiskStatus.MATCH and rec.stale_by is not None. One-line docstring: the status column text; "(stale)" marks a disk that equals a best that later unknown changes followed.
2. src/unrm/cli/commands.py: add disk_label to the `from unrm.cli.text import (...)` block in sorted position (after clean_text, before display_root). In `_print_files`, replace the status cell `r.disk.value` with `disk_label(r)`. In show_cmd's header line, replace `{rec.disk.value}` with `{disk_label(rec)}`. Change nothing else: `_file_json` keeps `"disk": rec.disk.value` (the JSON stays the enum value plus `stale`), and `_select` and verify_cmd keep comparing the enum.
3. src/unrm/tui/app.py: add disk_label to the text import block in sorted position. In refresh_files, replace the status cell `r.disk.value` with `disk_label(r)`. Leave visible_files (filter on r.disk.value, sort on STATUS_ORDER[r.disk]) as it is. In HELP, add one line directly after the `"exact (stale)" = ...` line: `"match (stale)" = the file on disk still equals those older bytes.`
4. Run `uv run ruff format src tests`, then every verify command below. All must pass.
5. Write the SUMMARY with: the definition of match (copy the Decision bullets from the objective), the RED/GREEN results, the test count, and the "Docs that become wrong" list from the objective, unedited, for Phase 5.
6. Make one atomic commit holding exactly the 8 files in files_modified, plus the SUMMARY if the executor workflow commits it with the code. Subject: `fix(engine): disk equal to best is match, even when stale (fix-plan 17, FT#2)`. Body, 3-4 short lines: _disk compares the disk with an EXACT best regardless of later events; verify's stale_match comes from the same status, so list match == exact + stale_match; list/show/TUI show "match (stale)", and JSON keeps disk plus stale; restore and --in-place are untouched. End with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Do not push.
  </action>
  <verify>
    <automated>uv run pytest -q tests/cli/test_commands.py tests/tui/test_app.py -k stale_match_status   # exit status [HEAD=5 EXPECT==0] (HEAD: none collected; tests written, code not: 1 with 2 failed; after: 2 passed)</automated>
    <automated>a=$(grep -c '^def disk_label(' src/unrm/cli/text.py); b=$(grep -c 'disk_label(' src/unrm/cli/commands.py); c=$(grep -c 'disk_label(' src/unrm/tui/app.py); echo "$a $b $c"; [ "$a" -eq 1 ] && [ "$b" -eq 2 ] && [ "$c" -eq 1 ]   # [HEAD=0 0 0 EXPECT==1 2 1]</automated>
    <automated>a=$(grep -c '"disk": rec.disk.value' src/unrm/cli/commands.py); b=$(grep -c 'r.disk.value == self.filter' src/unrm/tui/app.py); echo "$a $b"; [ "$a" -eq 1 ] && [ "$b" -eq 1 ]   # invariant: JSON and TUI filter keep the raw enum value [HEAD=1 1 EXPECT==1 1]</automated>
    <automated>git diff --quiet HEAD -- src/unrm/cli/safety.py && test -z "$(git diff --name-only HEAD -- src tests | grep -vxF -e src/unrm/engine/core.py -e src/unrm/engine/api.py -e src/unrm/cli/text.py -e src/unrm/cli/commands.py -e src/unrm/tui/app.py -e tests/engine/test_readonly_and_reports.py -e tests/cli/test_commands.py -e tests/tui/test_app.py)"   # run BEFORE the commit; invariant: restore layer untouched, nothing outside files_modified [HEAD=0 EXPECT==0]</automated>
    <automated>uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy src   # exit status [HEAD=0 EXPECT==0] (472 passed at HEAD 995e459; this plan adds 5, plus whatever 261215-vtv added)</automated>
    <automated>git log -1 --format=%s | grep -q 'fix-plan 17' && test -z "$(git status --porcelain -- src tests)"   # after the commit [HEAD=1 EXPECT==0]</automated>
  </verify>
  <done>list, show and the TUI show "match (stale)" for a stale record whose disk equals best, and plain values everywhere else. JSON is unchanged in shape. Restore code is untouched. pytest, ruff check, ruff format --check and mypy src pass. Exactly one new commit holds the 8 files.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| transcript JSONL -> engine best/stale_by | Logged writes decide which version is best and whether it is stale. Untrusted input, unchanged by this plan |
| disk -> _disk status | The current file on disk is compared with best. It can be a FIFO, a symlink, huge, or unreadable |
| engine status -> user (list/show/TUI/JSON/verify) | Users act on `match` / `changed`, for example deciding not to restore. This plan changes what `match` asserts |

## STRIDE Threat Register (ASVS L1)

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261215-vtw-01 | Spoofing (misleading status a user trusts) | core._disk MATCH for stale or removed records | medium | mitigate | MATCH only when best is EXACT and the disk bytes are byte-equal to best.content (_disk_equals: size first, then a full capped read of regular files only). Stale records show `match (stale)` in list, show and the TUI, and JSON keeps `stale: true` plus stale_by. Tests: test_disk_equal_to_best_is_match, test_disk_equal_to_best_json_says_match, test_stale_match_status_label, test_stale_match_status_shown |
| T-261215-vtw-02 | Spoofing (false match) | _disk on a partial best, or an unreadable / over-cap / special file | medium | mitigate | A PARTIAL or missing best is never MATCH (explicit EXACT check). _disk_equals returns False when the file can't be read, is over DISK_CAP or isn't regular, so the result is CHANGED. The existing test_disk_status_never_opens_special_files (FIFO, symlink to a dir) still passes |
| T-261215-vtw-03 | Tampering (restore writes the wrong thing) | restore / --in-place / --force paths | high | mitigate | No restore code reads FileRecord.disk (grep: safety.py has no DiskStatus use; the restore paths in commands.py don't touch rec.disk), and --in-place checks the filesystem directly. The Task 2 gate requires safety.py to be unchanged and nothing outside files_modified to change. The full restore test suite stays green |
| T-261215-vtw-04 | Repudiation (contradictory reports) | list vs verify counts | low | mitigate | verify.stale_match is derived from rec.disk, so list match == exact + stale_match by construction. The engine test asserts the invariant on both the stale and the removed-then-back case |
| T-261215-vtw-05 | Tampering (time-of-check) | verify uses scan-time rec.disk for stale_match but reads the disk at verify time for exact | low | accept | Both run within one command, milliseconds apart, on the same index. Before this plan, a disk change in between was already possible for every status |
| T-261215-vtw-SC | Tampering | npm/pip/cargo installs | high | accept | No installs in this plan. No new imports beyond names already in the project. No package-legitimacy gate needed |
</threat_model>

<verification>
- `uv run pytest -q tests/engine/test_readonly_and_reports.py tests/cli/test_commands.py tests/tui/test_app.py -k "disk_equal_to_best or stale_match_status"` [HEAD=5 EXPECT==0]: 5 passed. All 5 failed against HEAD src in the planning prototype.
- `uv run pytest -q` [HEAD=0 EXPECT==0]: 472 passed at HEAD 995e459, 477 in the prototype, plus 261215-vtv's additions.
- `uv run ruff check . && uv run ruff format --check .` and `uv run mypy src` [HEAD=0 EXPECT==0] are clean.
- Optional manual check, synthetic only: build bash_sed_i into the session scratchpad with tests.fixtures.build, write "foo\n" to s.txt, and run `uv run unrm --claude-dir <that tree>/.claude list`. The status reads `match (stale)` and the best column `exact (stale)`. `verify` prints "nothing to verify (0 files missing/changed)" and "still equal ...: 1".
</verification>

<success_criteria>
- Disk bytes equal to an EXACT best give MATCH regardless of later unknown, removed or partial events. Otherwise the status is CHANGED, or MISSING when the file is absent.
- list match count == verify exact + stale_match, and an engine test checks it.
- "match (stale)" appears in list, show and the TUI. JSON has `disk: "match"` and `stale: true`.
- Restore and --in-place behavior unchanged. safety.py untouched.
- All four gates green. One atomic commit. The SUMMARY lists the doc text that is now wrong, for Phase 5.
</success_criteria>

<output>
Create `.planning/quick/261215-vtw-fix-plan-item-17-disk-equals-best-is-match/261215-vtw-SUMMARY.md` when done
</output>
