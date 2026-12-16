---
phase: quick-261216-cid
plan: 01
type: execute
wave: 1
depends_on: ["261216-cic"]
files_modified:
  - src/unrm/engine/core.py
  - tests/engine/test_redteam.py
  - docs/review/fix-plan.md   # fallback path only (Task 2 budget stop); untouched on the normal path
autonomous: true

must_haves:
  truths:
    - "After the first step back, each further step back in a long timeline replays at most _EVERY + 1 events, not every event from the first one"
    - "Every version rebuilt from a checkpoint still passes content()'s sha256 check (no '(content not available)' diffs)"
    - "Callers that only move forward (restore --at, CLI show/diff, verify) create no checkpoints, so the RT-32 memory budget is unchanged"
    - "Existing replay tests (timeline replays once, content lines up after skew, big file memory bound, changed backup refused) still pass"
  artifacts:
    - path: src/unrm/engine/core.py
      provides: "_replay_to resumes from the cursor or the nearest checkpoint; _EVERY constant"
      contains: "_unrm_cps"
    - path: tests/engine/test_redteam.py
      provides: "test_going_back_replays_from_a_checkpoint, bounded by replay.step calls"
      contains: "test_going_back_replays_from_a_checkpoint"
  key_links:
    - from: tests/engine/test_redteam.py
      to: src/unrm/engine/core.py
      via: "monkeypatch core._EVERY; api.unified_diff -> core._bytes_of -> core.content -> core._replay_to"
    - from: src/unrm/engine/core.py
      to: src/unrm/engine/replay.py
      via: "advance(log, ev) reads log.state and adds to log.bases (RT-09/RT-29 skew check), so checkpoints copy bases"
---

<objective>
Item 15 (A gave the go-ahead for `core._replay_to`): stepping back in the TUI timeline currently replays from the first event, because `_replay_to` keeps only a forward-moving cursor. Each up-arrow costs O(i) replay steps, so walking back through a long history costs O(n^2).

Size judgement: a checkpoint every N events fits the roughly 30-line budget. It needs about 12-15 added lines, all inside `_replay_to` plus one constant and one import in `src/unrm/engine/core.py`, and no change to `replay.py`. So this plan fixes it; it is not the docs-only fallback. Task 2 still has a budget stop: if the change grows past the budget, take the documented fallback.

Purpose: up-arrow in the TUI timeline stays fast on long histories without breaking the RT-32 memory budget (fix-plan item 12).
Output: checkpointed `_replay_to` and one red-then-green test bounded by replay steps, not by time. One commit.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@./CLAUDE.md
@.planning/STATE.md
@HANDOFF.md
@src/unrm/engine/core.py
@tests/engine/test_redteam.py

Ground rules (CLAUDE.md, non-negotiable): `~/.claude` is read-only. Never put real log content in the repo, tests or reports; the test uses the synthetic `tests/fixturegen.Tree` only. No network. Never push. Work only in /Users/keelthebananapeel/unrm-b on branch fix/bugs-8-22.

Facts from reading the code (no need to re-derive):
- `core._replay_to(rec, i)` (core.py around line 209) keeps the cursor tuple `(events consumed k, first draft index of the last event base, that event's drafts list, live PathLog)` on `rec._unrm_cursor`. It reuses the cursor only when `i >= cur[1]`; otherwise it starts again from `(0, 0, [], PathLog(rec.path))`. A two-line `shortcut:` comment above the while loop records this limit.
- `replay.advance(log, ev)` reads and writes only `log.state` (an immutable tuple) and `log.bases` (a dict from text to a set of transcript Paths, added to with setdefault + set.add). It never touches `log.drafts`, `log.held` or `log.evs`. The drafts list it returns is not changed after it returns. Replayed drafts are never sealed, so `Draft.state` is not changed either.
- `replay.UNKNOWN` is the start state (`("U",)`); `PathLog` is a dataclass `PathLog(display, evs, drafts, state, bases, held)`.
- `content()` returns replayed bytes only if their sha256 equals `v.sha256`; otherwise it returns None and `unified_diff` prints "(content not available)". This is the correctness oracle.
- The TUI's `show_diff(i)` calls `api.unified_diff(vs[i-1], vs[i])`, which loads the older version first.
- Forward-only bulk callers: `restore --at` (commands.py `version_at` -> safety `api.content`) replays forward once per record. `verify` uses only held content.
- Existing pattern to copy: `test_timeline_diffs_replay_once` in tests/engine/test_redteam.py counts `replay.step` calls through `monkeypatch.setattr(replay, "step", counting)`. This works because `advance` looks `step` up in the replay module.
</context>

<tasks>

<task type="auto" tdd="true">
  <name>Task 1: Red test - stepping back is bounded by replay steps</name>
  <files>tests/engine/test_redteam.py</files>
  <behavior>
    - A 121-version history (one Write of 120 lines plus 120 single-line Edits, original=False), with core._EVERY set to 8.
    - Open the newest diff, take one step back (this step may replay from the start once and saves checkpoints), then step back one row at a time to the oldest row.
    - Each of those later steps calls replay.step at most 8 + 1 times, and no diff is "(content not available)\n".
    - At HEAD this fails on the call bound (about 118 calls on the first loop step), not on an AttributeError.
  </behavior>
  <action>
In tests/engine/test_redteam.py, change the engine import line to also import `core` (`from unrm.engine import api, core, replay`). Nothing in the file uses the name `core` yet (HEAD count 0).

Add `test_going_back_replays_from_a_checkpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None` directly after `test_timeline_diffs_replay_once`. In order:
1. `monkeypatch.setattr(core, "_EVERY", 8, raising=False)`. Use raising=False so that at HEAD, where the attribute does not exist yet, the test fails on the step bound rather than on AttributeError. Add a one-line comment saying so.
2. Build the fixture the same way as `test_timeline_diffs_replay_once`, but longer. `t = Tree(tmp_path)`, `s = t.session()`, then `s.write("f.txt", ...)` with 120 lines `l{i}\n`, then 120 `s.edit("f.txt", f"l{i}\n", f"L{i}\n", original=False)`. Take `vs = rec_of(scan(t), s.abs("f.txt")).versions` and assert `len(vs) == 121`.
3. Install the same nonlocal `calls` counter around `replay.step` as `test_timeline_diffs_replay_once`.
4. Open the newest row the way the TUI does: `api.unified_diff(vs[-2], vs[-1])`. Then take the first step back, `api.unified_diff(vs[-3], vs[-2])`, with a one-line comment: this step may replay once from the start and saves the checkpoints.
5. Loop i from `len(vs) - 3` down to 1. Reset `calls = 0`, call `api.unified_diff(vs[i - 1], vs[i])`, assert the result is not "(content not available)\n" (content() refuses bytes whose sha256 is wrong, so this proves every rebuilt version is exact), and assert `calls <= 8 + 1`. Add a one-line comment: bounded by replay steps, not time.

Keep lines within 100 characters (ruff line-length 100). Run the test now, before any core.py change, and confirm it fails on the bound. Do not commit yet; the item gets one commit in Task 3.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && out=$(uv run pytest -q tests/engine/test_redteam.py -k going_back_replays_from_a_checkpoint 2>&1); test $? -eq 1 && grep -cE "assert [0-9]+ <= " <<<"$out"  # step-bound failures [HEAD=0 EXPECT>=1]; run after Task 1, before Task 2 (pytest exit 5 at HEAD: test absent)</automated>
  </verify>
  <done>The new test exists, is collected, and fails at HEAD with an assertion on the replay.step count (for example `assert 118 <= (8 + 1)`), not with AttributeError or a collection error.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 2: Checkpoints in core._replay_to (green)</name>
  <files>src/unrm/engine/core.py</files>
  <behavior>
    - The Task 1 test passes; test_timeline_diffs_replay_once, test_content_lines_up_after_skew, test_big_file_many_edits_memory_is_bounded, test_content_refuses_changed_backup and test_skew_between_subagents_detected still pass.
    - A record replayed only forward never gets an `_unrm_cps` attribute.
  </behavior>
  <action>
All edits stay in src/unrm/engine/core.py. A gave the go-ahead for `_replay_to` (item 15). Do not edit replay.py or any other engine file.

1. Add `UNKNOWN` to the existing `from unrm.engine.replay import ...` line (let ruff order it).
2. Add a module constant `_EVERY = 64` just above `_replay_to`, with a one-line comment: the fewest events between replay checkpoints.
3. Rewrite the body of `_replay_to` and keep its signature and final return expression. Update the docstring: bytes of draft i, replayed forward with the scan's own rules from the cursor or the nearest checkpoint.
   a. Read `evs` and `cur` as today. Keep the comment explaining the cursor tuple, and add one comment line for the checkpoint tuple: (events consumed, first draft index, those drafts, log state, copy of log bases).
   b. `cps = getattr(rec, "_unrm_cps", None)`. If `cps` is None and `cur` exists and `i < cur[1]` (the first step back), set `cps = rec._unrm_cps = []`, with `# type: ignore[attr-defined]` like the cursor line. One-line why: checkpoints start on the first step back, so forward-only callers (restore --at, show, verify) keep no extra file texts (RT-32 memory budget).
   c. `cp` = the last entry of `cps` whose index-1 field (first draft index) is <= i. Walk the list in reverse and use None when cps is None or empty. The first draft index rises with k, so the last match is the nearest.
   d. Choose where to start. Resume the live cursor (`k, base, drafts, log = cur`) when `cur` exists, `cur[1] <= i`, and either cp is None or `cp[1] <= cur[1]`. Otherwise unpack `k, base, drafts, state, bases` from cp, or from `(0, 0, [], UNKNOWN, {})` when cp is None, and build `log = PathLog(rec.path, state=state, bases=...)`, passing a fresh dict that copies each set (a dict comprehension over bases.items() that calls set() on each value).
   e. `every = max(_EVERY, len(evs) // 16)`, with a one-line comment: at most about 16 checkpoints per record, because each keeps one file text alive.
   f. In the existing while loop, after `k += 1`: if `cps` is not None and `k == (len(cps) + 1) * every`, append `(k, base, drafts, log.state, <copy of log.bases as in d>)`. Use equality, not >=. That keeps checkpoints evenly spaced and never appends a duplicate when an already-checkpointed stretch is replayed again from an earlier checkpoint.
   g. Copy `bases` both when saving and when restoring. advance() adds to log.bases, and the RT-09/RT-29 skew check reads it. A shared dict would let later events' bases leak into an earlier checkpoint, misalign drafts, and make content() return None. The `drafts` list and `log.state` are never changed after advance returns, so share them as they are.
   h. Delete the two-line `shortcut:` comment above the while loop, because this item fixes that limit. Leave `unified_diff`'s "older first" comment alone; it is still true for the cursor.
4. Run mypy on core.py. If unpacking from the `cp or (...)` fallback makes mypy complain about the type of `drafts` or `log`, fix it with a local annotation, not a cast-heavy rewrite.

Budget stop (user condition: about 30 lines). If `git diff --numstat -- src/unrm/engine/core.py` shows more than 30 added lines, or the fix turns out to need a change outside `_replay_to` and its import and constant (for example in replay.py), stop. In that case run `git checkout -- src/unrm/engine/core.py tests/engine/test_redteam.py` and leave the original shortcut comment as it is. Under the "## Follow-ups found while planning Phase 2" heading in docs/review/fix-plan.md, add one line: "Item 15 (going back in the TUI timeline replays from the first event): decided not to fix, <reason with the measured line count>; the shortcut: comment in core._replay_to stays." Commit only that in Task 3, and say so in the summary.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q tests/engine/test_redteam.py -k "going_back_replays_from_a_checkpoint or timeline_diffs_replay_once or content_lines_up_after_skew or many_edits_memory_is_bounded or content_refuses_changed_backup or skew_between_subagents_detected"</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && out=$(git diff --numstat -- src/unrm/engine/core.py) && added=$(cut -f1 <<<"$out") && test "${added:-0}" -ge 1 && test "$added" -le 30  # core.py added lines [HEAD=0 EXPECT>=1], and at most 30 (the user's size budget)</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && test "$(grep -c 'going back restarts the replay from the first event' src/unrm/engine/core.py)" -eq 0  # old shortcut comment [HEAD=1 EXPECT==0]</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && test "$(grep -v '^\s*#' src/unrm/engine/core.py | grep -c '_unrm_cps')" -ge 1  # checkpoint attribute in code [HEAD=0 EXPECT>=1]</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run mypy src</automated>
  </verify>
  <done>The Task 1 test is green and the five existing replay/content tests stay green. The core.py diff adds at most 30 lines and touches only `_replay_to`, its import line and the `_EVERY` constant. The old shortcut comment is gone and mypy is clean. Or, on the budget stop, both files are reverted and the fix-plan Follow-ups line is written.</done>
</task>

<task type="auto">
  <name>Task 3: Gates and one commit</name>
  <files>src/unrm/engine/core.py, tests/engine/test_redteam.py</files>
  <action>
Run the four gates from HANDOFF "Workflow per item" as separate commands. All must pass: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`. If `ruff format --check` fails, run `uv run ruff format src/unrm/engine/core.py tests/engine/test_redteam.py` (only these two files) and re-run all four.

Stage only `src/unrm/engine/core.py` and `tests/engine/test_redteam.py` (on the budget-stop path, only `docs/review/fix-plan.md`). Do not stage `.planning/`, HANDOFF.md, COORD.md or other items' files. Make one commit on fix/bugs-8-22 with subject `fix(core): going back in the timeline replays from a checkpoint (item 15)`. Add a two-line body: checkpoints every max(64, events/16) events, started on the first step back so forward-only callers keep no extra texts, and a test bounded by replay.step calls. End the message with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Do not push.

The SUMMARY must state the item number (15), the commit hash and the files touched, so the orchestrator can send A the one-line report HANDOFF asks for.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy src</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && msg=$(git log -1 --format=%B) && grep -qF 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>' <<<"$msg" && st=$(git status --short -- src tests) && test -z "$st"</automated>
  </verify>
  <done>All four gates are green. HEAD is one new commit on fix/bugs-8-22 touching only core.py and test_redteam.py (or only fix-plan.md on the budget-stop path), with the trailer. Nothing is pushed, and src/ and tests/ have no uncommitted changes.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| logs -> rebuilt bytes | Replayed content feeds restore and the TUI diff; wrong bytes labelled as a version would be silent data corruption |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261216-cid-01 | Tampering | core._replay_to checkpoint restore | high | mitigate | Copy log.bases on save and on restore so a checkpoint never sees later events. content()'s sha256 gate is unchanged, so misaligned bytes come back as None, never as a version. The Task 1 test checks every rebuilt version passes that gate. |
| T-261216-cid-02 | Denial of service | memory held by checkpoints on FileRecord | medium | mitigate | Checkpoints start only on the first step back (forward-only restore --at, show and verify keep none) and are capped near 16 per record. test_big_file_many_edits_memory_is_bounded (100 MB peak) must stay green. |
| T-261216-cid-SC | Tampering | package installs | low | accept | No packages are installed or added by this plan. |
</threat_model>

<verification>
- Task 1 test went red at HEAD on the replay.step bound, then green after Task 2.
- Full gates green: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`.
- `git show --stat HEAD` lists only src/unrm/engine/core.py and tests/engine/test_redteam.py.
</verification>

<success_criteria>
- Each step back after the first replays at most `every` + 1 events (with every = 8 in the test), instead of every event from the first one.
- Every rebuilt version passes content()'s sha256 check.
- Forward-only callers get no checkpoints, and the RT-32 memory test still passes.
- One commit with the Co-Authored-By trailer, not pushed. Or, on the budget stop, a Follow-ups line saying it was decided not to fix, with the reason.
</success_criteria>

<output>
Create `.planning/quick/261216-cid-item-15-a-gave-the-go-ahead-going-back-in-the-tui-timeline-r/261216-cid-SUMMARY.md` when done. Include the item number, commit hash, files touched, the red and green test output lines, and the measured core.py added-line count.
</output>
