---
phase: quick-261216-cic
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - tests/tui/test_app.py
  - tests/engine/test_readonly_and_reports.py
  - src/unrm/engine/core.py
  - src/unrm/engine/api.py
autonomous: true

must_haves:
  truths:
    - "Pressing q while core.scan is in its per-file record-building loop (after every transcript has streamed) stops the scan thread within 1 s. At HEAD the thread runs on until every file is built (over 5 s in the test)"
    - "core.scan calls progress(len(found), len(found)) once per file, right before `_record(log)`. If the callback raises, no further file is built. Files skipped earlier in the loop (outside --project, only 'absent' rows) get no call"
    - "With progress=None (the CLI path) the engine makes no extra calls and its output is unchanged. The full suite passes"
    - "The RT-36 in-transcript cancel (per decoded record, from 261215-jq8) still works: the in-transcript case of test_quit_cancels_scan stays green"
    - "src/unrm/tui/app.py is unchanged. q -> action_quit -> workers.cancel_all() -> the worker's cb sees worker.is_cancelled at the next per-file call and raises WorkerCancelled"
  artifacts:
    - path: src/unrm/engine/core.py
      provides: "In scan's `for gk, log in logs.items()` loop: `if progress is not None: progress(len(found), len(found))` (with a one-line why comment) directly before `rec = _record(log)`"
    - path: src/unrm/engine/api.py
      provides: "The Progress comment also says: once per file while building records, with done == total. Signature unchanged"
    - path: tests/tui/test_app.py
      provides: "test_quit_cancels_scan parametrized over (records.parse_ts, 2000) 'in-transcript' and (core._record, 1000) 'per-file'"
    - path: tests/engine/test_readonly_and_reports.py
      provides: "test_stats_and_filters checks that every (0, 1) tick comes before the first (1, 1), and that (1, 1) is called 1 + len(idx.files) times"
  key_links:
    - from: src/unrm/engine/core.py
      to: src/unrm/engine/api.py
      via: "core.scan calls the Progress callback per built file; the Progress comment documents the new call"
    - from: src/unrm/tui/app.py
      to: src/unrm/engine/core.py
      via: "UnrmApp.scan's cb (it raises WorkerCancelled once worker.is_cancelled) is passed through api.scan to core.scan as progress"
---

<objective>
HANDOFF item 14 (an RT-36 follow-up). Window A gave the go-ahead for the engine edit in src/unrm/engine/core.py, function `scan`, so no new ask is needed. Pressing `q` in the TUI once every transcript has streamed leaves the scan thread running until every file record is built.

Root cause, confirmed at HEAD 61d508d. Fix 261215-jq8 (commit 6cde00b) made `core.scan` call `progress` once per decoded record inside `Scanner.scan_file`, plus once after each transcript. After the transcript loop, `core.scan` runs `run(merged)` and then the loop `for gk, log in logs.items(): ... rec = _record(log)`. That loop never calls `progress`, so the TUI's cancel check (`cb` raises `WorkerCancelled` when `worker.is_cancelled`) never runs there. `_record` calls `_disk`, which reads each file that still exists (up to DISK_CAP, 50 MB) to compare it with the best version. On a real tree that is the slow part. Measured in planning on 5000 synthetic files: `run()` takes 12 ms in total and is in memory. That is why the item names only the `_record` loop, and why `run()` keeps no cancel point.

Decided fix (it reuses jq8's mechanism, the documented "raise to cancel" Progress callback, and adds no parameter because engine/api.py is frozen): put `if progress is not None: progress(len(found), len(found))` right before `rec = _record(log)`. The values stay honest: every transcript is done. The TUI shows a full bar while records are built. The CLI passes no progress, so it pays one None check per file.

Measured in planning on a scratch copy (/private/tmp/claude-501/s/974144604783/scratchpad/cic/copy; the worktree was not touched):
- At HEAD with the new tests: the per-file case fails at `assert stopped.wait(5)`, and test_stats_and_filters fails with `assert 1 == (1 + 2)`. The in-transcript case passes.
- With the 2-line core.py change: all 3 pass in 3 of 3 runs (0.38-0.41 s per TUI case).
- Full gates on the copy: 592 passed, ruff check clean, ruff format --check clean ("42 files already formatted"), mypy src clean.

Purpose: `q` really quits at every stage of a long first scan.
Output: a 2-line engine change, a 1-line comment change in api.py, the parametrized TUI test and an updated engine progress assertion, all in one commit.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@./CLAUDE.md
@./HANDOFF.md
@.planning/STATE.md
@.planning/quick/261215-jq8-fix-plan-item-13-tui-quit-hangs-during-scan/261215-jq8-SUMMARY.md
@src/unrm/engine/core.py
@src/unrm/engine/api.py
@tests/tui/test_app.py
@tests/engine/test_readonly_and_reports.py

Ground rules from CLAUDE.md, all of which apply:
1. `~/.claude` is read-only.
2. Real logs never go into the repo, tests or reports. Use tests/fixturegen.py `Tree` only.
3. No network.
4. Restore never destroys data.
5. Every log path is untrusted.
6. Write our own code.
7. Ask before pushing or installing.
8. README claims must be measured.

Cross-item notes for this batch (items run in sequence, in catalog order, on one checkout):
- Sibling 261216-cid (item 15) edits `core._replay_to` in the same core.py, after this item. There is no dependency, but do not touch `_replay_to`.
- Sibling 261216-cik ticks RT-36 in docs/review/red-team.md later, citing the commits from `git log --grep RT-`. This commit's subject names RT-36 so that cik finds it. This item leaves docs/review/ alone.
- Interfaces in use: `Progress = Callable[[int, int], None]` (api.py). `core.scan(claude_dir, flt=None, progress=None) -> Index`. `core._record(log: PathLog) -> FileRecord` is looked up as a module global at call time, so `monkeypatch.setattr(core, "_record", ...)` reaches it.
</context>

<tasks>

<task type="tracer" tdd="true">
  <name>Task 1: red tests for q during record building, then the per-file cancel point in core.scan</name>
  <files>tests/tui/test_app.py, tests/engine/test_readonly_and_reports.py, src/unrm/engine/core.py, src/unrm/engine/api.py</files>
  <behavior>
    - test_quit_cancels_scan[in-transcript]: patch records.parse_ts with a slow wrapper (10 ms per call) and press q after 20 calls. The scan thread stops within 1 s and fewer than 2000 calls run. It is green at HEAD and must stay green.
    - test_quit_cancels_scan[per-file]: patch core._record with the same slow wrapper and press q after 20 built files. The scan thread stops within 1 s and fewer than 1000 files are built. It is red at HEAD.
    - test_stats_and_filters: on an unfiltered scan of the garbled_line tree, every (0, 1) tick comes before the first (1, 1), and (1, 1) is called exactly 1 + len(idx.files) times (the after-transcript call plus one per built file). It is red at HEAD (1 != 3).
  </behavior>
  <action>
RED first (HANDOFF workflow step 2). Edit the tests and run them before touching src.

1. tests/tui/test_app.py:
   - Change the engine import to `from unrm.engine import api, core, records`.
   - Turn the existing `test_quit_cancels_scan` (line ~164) into a parametrized test. Keep its name and its Tree setup: one session, 1000 `s.write(f"f{i}.txt", "x\n")`, then `t.finish()`. That gives one transcript, 2000 decoded records and 1000 files.
   - Add `@pytest.mark.parametrize(("mod", "name", "n"), [(records, "parse_ts", 2000), (core, "_record", 1000)], ids=["in-transcript", "per-file"])` and add `mod, name, n` to the signature.
   - Replace `real_ts` with `real = getattr(mod, name)`. Rename `slow_ts(v)` to `slow(*a)`, returning `real(*a)`. Keep the call counter, the `mid.set()` at call 20 and the `abort` gate, and sleep `0.01` per call. Update its comment: uncancelled, at least 1000 calls x 10 ms is more than 10 s, so a missing cancel point fails `stopped.wait(5)`.
   - Patch with `monkeypatch.setattr(mod, name, slow)`. Keep the `api.scan` wrapper that records `stop_at`, the `run_test` / `pilot.press("q")` flow, and `abort.set()` in `finally`.
   - Change the last assertion to `assert calls < n`.
   - Update the docstring to cover both stages: RT-36 inside one big transcript, and item 14 in the per-file record-building loop after it.
2. tests/engine/test_readonly_and_reports.py, test_stats_and_filters (line ~113): replace the assertion `calls[-1] == (1, 1) and set(calls[:-1]) == {(0, 1)}` with two asserts. First, `calls.index((1, 1)) == calls.count((0, 1))`: the ticks inside the file come first. Second, `calls.count((1, 1)) == 1 + len(idx.files)`: one call after the transcript, then one per built file. `idx` is the unfiltered scan of the same garbled_line tree, already bound a few lines above. This edit is needed because the new per-file call breaks the old assertion.
3. Run `uv run pytest -q "tests/tui/test_app.py::test_quit_cancels_scan" tests/engine/test_readonly_and_reports.py::test_stats_and_filters`. Expect exactly 2 failed, 1 passed: the per-file case at `stopped.wait(5)` and test_stats_and_filters with 1 != 3. If the per-file case passes at HEAD, stop and report, because the test is not proving anything.

GREEN (HANDOFF step 3, smallest change; A's go-ahead covers this engine edit):
4. src/unrm/engine/core.py, in `scan`, inside `for gk, log in logs.items():`. Directly before `rec = _record(log)`, after the two `continue` skips, add `if progress is not None:` followed by `progress(len(found), len(found))`. Add a one-line comment on the `if` line, such as `# item 14: a raise here cancels between files`. Change nothing else: do not touch `run(merged)`, `_record`, `_disk` or `_replay_to` (sibling cid owns `_replay_to`).
5. src/unrm/engine/api.py, on the comment above `Progress` (lines ~172-173): extend it so it also says the callback is called once per file while records are built, with done == total. Keep "raise to cancel" and the signature. This is a comment-only change to the frozen API file.
6. Re-run the step 3 command and expect 3 passed. Run it 3 times. Each TUI case should finish in well under 1 s.
  </action>
  <verify>
    <automated>uv run pytest -q "tests/tui/test_app.py::test_quit_cancels_scan" tests/engine/test_readonly_and_reports.py::test_stats_and_filters   [HEAD: 2 failed, 1 passed (after the RED edits) EXPECT: 3 passed]</automated>
    <automated>grep -c "progress(len(found), len(found))" src/unrm/engine/core.py   [HEAD=0 EXPECT==1]</automated>
    <automated>grep -c '(core, "_record", 1000)' tests/tui/test_app.py   [HEAD=0 EXPECT==1]</automated>
    <automated>grep -c "1 + len(idx.files)" tests/engine/test_readonly_and_reports.py   [HEAD=0 EXPECT==1]</automated>
    <automated>grep -c "once per file" src/unrm/engine/api.py   [HEAD=0 EXPECT==1]</automated>
    <automated>git -C /Users/keelthebananapeel/unrm-b diff --quiet HEAD -- src/unrm/tui/app.py src/unrm/engine/records.py src/unrm/engine/replay.py   [EXPECT exit 0: those files unchanged]</automated>
  </verify>
  <done>The per-file case and test_stats_and_filters went red before the src edit and green after it. The in-transcript case stayed green throughout. core.py gains exactly 2 lines in scan, and api.py changes only its Progress comment.</done>
</task>

<task type="auto">
  <name>Task 2: four gates, one commit</name>
  <files>tests/tui/test_app.py, tests/engine/test_readonly_and_reports.py, src/unrm/engine/core.py, src/unrm/engine/api.py</files>
  <action>
1. Run the four HANDOFF gates as separate commands. All four must pass: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`. If ruff format complains, run `uv run ruff format` on the four files of this item only, then re-run the check. Fix anything else they flag in these four files only.
2. Make exactly one commit on branch fix/bugs-8-22. Stage exactly these four paths: `git add src/unrm/engine/core.py src/unrm/engine/api.py tests/tui/test_app.py tests/engine/test_readonly_and_reports.py`. Never use `git add -A`. Leave COORD.md and .planning/ unstaged, because the orchestrator commits .planning/.
   - Subject: `fix(core): q also cancels the scan while file records are built (item 14, RT-36 follow-up)`.
   - Body (1-2 lines): core.scan now calls the progress hook once per file before `_record`, so the TUI's raise-to-cancel stops between files. `run()` keeps no cancel point because it is in-memory.
   - The last line must be `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
   - Do not push (ground rule 7).
3. In the SUMMARY, list the commit hash and the four touched files, so the orchestrator can send A the one-line note the HANDOFF asks for (item number, hash, files). Record the red and green evidence from Task 1.
  </action>
  <verify>
    <automated>uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy src</automated>
    <automated>set -o pipefail; git -C /Users/keelthebananapeel/unrm-b log -1 --format=%B | grep -cE '^fix\(core\): q also cancels the scan|^Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>$'   [HEAD=1 EXPECT==2] (subject plus trailer in the new commit)</automated>
    <automated>git -C /Users/keelthebananapeel/unrm-b show --name-only --format= HEAD | sort | tr '\n' ' '   [EXPECT: src/unrm/engine/api.py src/unrm/engine/core.py tests/engine/test_readonly_and_reports.py tests/tui/test_app.py]</automated>
  </verify>
  <done>All four gates pass. One commit touches exactly the four files, with the subject and trailer above, and nothing is pushed. The SUMMARY names the hash and the files.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| TUI key press -> scan worker thread | q sets the cancel flag. The engine has to honour it at a cancel point, or exiting the process blocks on the thread |
| ~/.claude logs -> engine | Unchanged by this item. The tests use synthetic `Tree` fixtures only |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261216-cic-01 | D | core.scan per-file `_record` loop | low | mitigate | A cancel point per file through the existing Progress hook, proven by test_quit_cancels_scan[per-file] (stop within 1 s, fewer than 1000 files built) |
| T-261216-cic-02 | I | tests/tui/test_app.py | low | mitigate | The test builds its tree with tests/fixturegen.py `Tree` in tmp_path. No real log content is used (ground rule 2) |
| T-261216-cic-03 | T | ~/.claude | low | accept | The change only adds a callback call. Scan stays read-only, and the tests point at tmp_path, never at ~/.claude (ground rule 1) |
| T-261216-cic-SC | Tampering | package installs | low | accept | Nothing is installed. Only `uv run` runs, against the existing .venv |
</threat_model>

<verification>
- Red before green is recorded: 2 failed, 1 passed after the test edits at HEAD, then 3 passed after the src edit.
- `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy src` all pass.
- git diff of the commit: core.py +2 lines in scan, api.py's Progress comment only, the two test files. app.py, records.py and replay.py are unchanged.
</verification>

<success_criteria>
- q during the per-file record-building step stops the scan thread within 1 s (test_quit_cancels_scan[per-file]).
- q inside one big transcript still stops within 1 s (test_quit_cancels_scan[in-transcript]).
- The CLI path (progress=None) is unchanged, and the full suite is green.
- One commit, not pushed, ending with the Co-Authored-By trailer.
</success_criteria>

<output>
Create `.planning/quick/261216-cic-item-14-a-gave-the-go-ahead-tui-q-after-streaming-core-scan/261216-cic-SUMMARY.md` when done
</output>
