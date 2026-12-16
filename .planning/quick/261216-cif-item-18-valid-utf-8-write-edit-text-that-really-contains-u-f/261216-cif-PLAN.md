---
phase: quick-261216-cif
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - tests/engine/test_redteam.py
  - src/unrm/engine/records.py
  - docs/design.md
autonomous: true

must_haves:
  truths:
    - "A Write whose content contains U+FFFD is the best version, labelled exact, and api.content returns its UTF-8 bytes (U+FFFD becomes EF BF BD). This holds for a new file, for a file Claude itself wrote earlier with U+FFFD (both Writes exact), and for a file Claude had seen with U+FFFD because it is not UTF-8 (latin-1)"
    - "When a Write's logged originalFile contains U+FFFD, no exact version is made from that originalFile: the timeline holds only the Write version(s), all exact. At HEAD this case wrongly adds an exact originalFile version (probe on a synthetic tree: exact sources [originalFile, Write])"
    - "An Edit or MultiEdit whose new_string adds U+FFFD to a file Claude saw without U+FFFD stays exact, with UTF-8 bytes (already true at HEAD; the test pins it)"
    - "Window A's bug-5 choice is unchanged: a Read showing U+FFFD stays unknown (LOSSY_READ), and an Edit/MultiEdit whose logged original or old_string shows U+FFFD stays unknown (LOSSY_EDIT), even when the file really is valid UTF-8 (unknown beats a wrong exact). The existing tests test_lossy_read_unknown, test_lossy_edit_is_unknown and test_lossy_read_after_write_keeps_best pass unchanged"
    - "docs/design.md section 2.3 has one bullet stating the U+FFFD rule: lossy views (Read, Edit/MultiEdit original/old_string, Write originalFile) are not exact; text Claude Code wrote (Write content, Edit new_string) is exact; plus the trade-off"
  artifacts:
    - path: tests/engine/test_redteam.py
      provides: "test_write_with_fffd_stays_exact (prior in new/own/lossy) and test_edit_adding_fffd_stays_exact (Edit and MultiEdit), placed after test_lossy_read_after_write_keeps_best"
    - path: src/unrm/engine/records.py
      provides: "Write branch: a logged originalFile that _lossy() flags is dropped (base = None) before ev('full', ..., Source.WRITE, (body, base))"
    - path: docs/design.md
      provides: "one U+FFFD bullet in section 2.3 Replay, after the 'Byte rules' bullet"
  key_links:
    - from: src/unrm/engine/records.py
      to: src/unrm/engine/replay.py
      via: "step() 'full' branch only emits Draft(('E', base), Source.ORIGINAL_FILE) when base is not None, so base = None means no originalFile version (same path as an older Write without originalFile)"
    - from: tests/engine/test_redteam.py
      to: src/unrm/engine/api.py
      via: "api.scan(t.claude) then api.content(rec, rec.best): the same path list, restore and the TUI use"
---

<objective>
Item 18 (HANDOFF "Over-cautious labels"; window A gave the go-ahead for records.py LOSSY_READ/LOSSY_EDIT). Claim to prove: text Claude Code itself wrote stays authoritative even when it contains U+FFFD, and only lossy views of a file are downgraded.

What the planner found on synthetic trees (scratchpad probes, no real logs):
- A Write with U+FFFD in its content: exact, bytes EF BF BD. Green at HEAD.
- An Edit or MultiEdit that adds U+FFFD through new_string to a clean file: exact. Green at HEAD (A's _lossy checks only the original and old_string, never new_string).
- A Write over a file Claude had seen with U+FFFD (a latin-1 file), with originalFile logged: the Write is exact, but replay also emits an EXACT originalFile version holding text with U+FFFD. Its real bytes are unknown, so this is a wrong exact. RED at HEAD. It is the Write counterpart of A's bug 5. The Edit/MultiEdit branches already return unknown before any originalFile version is emitted, but the Write branch passes the lossy base through.
- An Edit of a valid UTF-8 file that really contains U+FFFD, with originalFile logged: unknown (LOSSY_EDIT). This is A's deliberate safe-direction trade-off (bug 5). It stays as it is and gets documented. The scanner sees one record at a time and cannot tell a real U+FFFD from a lossy decode.

Decision: the test is red for the lossy-original Write case, so records.py changes. The fix is the smallest one that adds no noise: in the Write branch, drop a lossy originalFile (base = None). The Write then follows the existing path for a Write without originalFile, which older Claude Code versions already produce. It emits no wrong exact version, and it adds no false unknown when the file is one Claude itself wrote with U+FFFD (there, base equals the current state and no originalFile version was emitted anyway). Edit/MultiEdit/Read branches, LOSSY_READ, LOSSY_EDIT and _lossy stay unchanged.

Ground rules (CLAUDE.md, non-negotiable): ~/.claude is read-only; never put real log content in the repo, tests, commits or reports (synthetic strings only, as below); no network; restore never destroys data; every log path is untrusted; ask before pushing or installing. Work only in /Users/keelthebananapeel/unrm-b on branch fix/bugs-8-22; never touch /Users/keelthebananapeel/unrm. Never push.

Output: two tests, a two-line change in records.py, one design.md bullet, one commit.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@CLAUDE.md
@HANDOFF.md
@.planning/STATE.md
@src/unrm/engine/records.py
@tests/engine/test_redteam.py

Interfaces the executor needs (already in the tree, do not re-derive):
- tests/engine/test_redteam.py already imports `Tree, canon` from tests.fixturegen, `api` from unrm.engine, and `LOSSY_EDIT, LOSSY_READ` from unrm.engine.records. It defines `scan(t)` (calls t.finish() then api.scan(t.claude)) and `rec_of(idx, path)`.
- fixturegen Session: `write(path, content, *, original=True)` logs originalFile = the tree's current text for that path (None if absent); `edit(path, old, new, *, original=True)`; `multi_edit(path, [(old, new), ...], original=True)`; `abs(path)`. Setting `t.files[canon(s.abs(name))] = text` before a tool call is how the existing lossy tests fake "the file as Claude saw it" (see test_lossy_edit_is_unknown).
- api.Version.content may be None even when EXACT (memory budget): read bytes with `api.content(rec, v)`.
- records.py Write branch: `base = _s(tur_d, "originalFile")` is set before `if name == "Write":`; the branch ends with `ev("full", p, Source.WRITE, (body, base))` then `return`. `_lossy(*texts)` is defined at the bottom of records.py.
- replay.step 'full': `if base is not None and state != ("E", base)` emits the Source.ORIGINAL_FILE draft.
</context>

<tasks>

<task type="tracer" tdd="true">
  <name>Task 1: Tests for U+FFFD written by Claude (red on the lossy-original Write), then drop a lossy Write originalFile</name>
  <files>tests/engine/test_redteam.py, src/unrm/engine/records.py</files>
  <behavior>
    - test_write_with_fffd_stays_exact[new]: a Write of "caf�,2\n" to a new file gives versions with sources [Write], all exact; best is the Write; api.content(rec, rec.best) == b"caf\xef\xbf\xbd,2\n". Green at HEAD.
    - test_write_with_fffd_stays_exact[own]: a Write of "caf�,1\n", then a Write of "caf�,2\n" (originalFile logged, equals the first Write) gives sources [Write, Write], all exact, with the same best bytes. Green at HEAD and must stay green, so the fix adds no unknown noise for a file that really contains U+FFFD.
    - test_write_with_fffd_stays_exact[lossy]: the file as Claude saw it is "caf�,1\n" (a latin-1 file), then a Write of "caf�,2\n" with originalFile logged gives sources [Write] only, all exact, with the same best bytes. RED at HEAD: sources are [originalFile, Write], and the originalFile version is a wrong exact.
    - test_edit_adding_fffd_stays_exact[edit / multi]: a Write of "one\ntwo\n", then an Edit (or a MultiEdit with one op) replacing "two" with "t�o", gives best.source EDIT (or MULTI_EDIT), quality exact, and api.content(rec, rec.best) == "one\nt�o\n".encode(). Green at HEAD; this pins that new_string is never checked by _lossy.
  </behavior>
  <action>
1. In tests/engine/test_redteam.py, directly after test_lossy_read_after_write_keeps_best (before the "# RT-31" divider), add two tests that use only the synthetic strings in the behavior block:
   - test_write_with_fffd_stays_exact, parametrized on `prior` with values "new", "own", "lossy" (ids are the values). Build a Tree and a session. For "own", first do s.write("data.csv", "caf�,1\n"). For "lossy", set t.files[canon(s.abs("data.csv"))] = "caf�,1\n" with the trailing comment "a latin-1 file as Claude saw it" (the same wording as test_lossy_edit_is_unknown). Then s.write("data.csv", "caf�,2\n"). Assert that [v.source for v in rec.versions] equals [api.Source.WRITE] * (2 if prior == "own" else 1), that every version is api.Quality.EXACT, that rec.best is not None and rec.best.source is api.Source.WRITE, and that api.content(rec, rec.best) == b"caf\xef\xbf\xbd,2\n". Add a one-line comment on the test: item 18, a Write's text is what Claude Code wrote, so a U+FFFD in it is real (UTF-8 EF BF BD); a logged original that shows U+FFFD is a lossy view and must not become an exact version.
   - test_edit_adding_fffd_stays_exact, parametrized on `multi` with False and True. s.write("a.txt", "one\ntwo\n"), then either s.multi_edit("a.txt", [("two", "t�o")]) or s.edit("a.txt", "two", "t�o"). Assert that rec.best is not None, that rec.best.source is api.Source.MULTI_EDIT when multi else api.Source.EDIT, that its quality is EXACT, and that api.content(rec, rec.best) == "one\nt�o\n".encode().
2. Run `uv run pytest -q tests/engine/test_redteam.py -k fffd` and confirm that exactly 1 test fails: test_write_with_fffd_stays_exact[lossy], with an originalFile source in the versions. If any other case fails, stop and report it; do not change records.py to chase it. If [lossy] is unexpectedly green, do not touch records.py: keep the tests, go on to Task 2, and say so in the summary (the item says change records.py only if the test is red).
3. Fix (only because [lossy] is red). In src/unrm/engine/records.py, Write branch, immediately before the line ev("full", p, Source.WRITE, (body, base)), add: if _lossy(base), then base = None. Put a one-line comment on it saying the bytes behind U+FFFD in the logged original are gone, so it gives no exact version, while the Write's own text stays exact (item 18). This reuses the existing path for a Write without originalFile; replay.step then emits no originalFile draft. Keep the comment within the 100-column limit. Do NOT touch the Edit/MultiEdit `_lossy` checks, the Read branches, LOSSY_READ, LOSSY_EDIT, the `_lossy` helper or replay.py. Emitting an extra unknown event instead was rejected: it would add a false unknown in the "own" case, which is the over-caution item 18 is about.
4. Re-run `uv run pytest -q tests/engine/test_redteam.py` (whole file, so A's lossy tests are included) and confirm all green.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q tests/engine/test_redteam.py</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q tests/engine/test_redteam.py -k "fffd or lossy"</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && grep -v '^\s*#' src/unrm/engine/records.py | grep -cF '_lossy(base)'  [HEAD=0 EXPECT==1]</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && grep -cE 'def test_(write_with|edit_adding)_fffd_stays_exact' tests/engine/test_redteam.py  [HEAD=0 EXPECT==2]</automated>
  </verify>
  <done>Before the fix, only test_write_with_fffd_stays_exact[lossy] failed (red recorded in the summary). After the fix, all 5 new test cases and the existing lossy tests pass. records.py differs from HEAD by only the Write-branch guard and its comment (git diff --stat shows records.py with about 2 insertions).</done>
</task>

<task type="auto">
  <name>Task 2: One design.md bullet, all four gates, one commit</name>
  <files>docs/design.md</files>
  <action>
1. In docs/design.md section "### 2.3 Replay (per path)", insert one new bullet directly after the "- Byte rules: ..." bullet (before the blank line and the "`best` = ..." paragraph). Write it as one line of plain prose with this meaning: U+FFFD (item 18). Claude Code shows a file that is not valid UTF-8 with U+FFFD, so a lossy view is never exact: a Read showing it is UNKNOWN (LOSSY_READ), an Edit/MultiEdit whose original or old_string shows it is UNKNOWN (LOSSY_EDIT), and a Write's originalFile showing it is dropped (no BASE version). Text Claude Code itself wrote stays EXACT even when it contains U+FFFD (a Write's content, an Edit's new_string; restored as UTF-8 EF BF BD). Trade-off: an Edit of a valid UTF-8 file that really contains U+FFFD is UNKNOWN too, which is the safe direction. Use the literal "U+FFFD" in the bullet. Do not edit any other part of design.md.
2. Run the four gates as separate commands, all must pass: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`. If ruff format --check fails only on the two touched Python files, run `uv run ruff format tests/engine/test_redteam.py src/unrm/engine/records.py` and re-run all four.
3. Commit on fix/bugs-8-22 with exactly these files: tests/engine/test_redteam.py, src/unrm/engine/records.py, docs/design.md. Do not stage .planning/, COORD.md or anything else. Subject: "fix(records): Write text with U+FFFD stays exact; a lossy Write originalFile is not (item 18)". Body, 2-3 short lines: the Write branch now drops a logged originalFile that shows U+FFFD, which was emitted as an exact version even though its real bytes are unknown (the Write counterpart of bug 5); text Claude wrote (Write content, Edit new_string) stays exact, now with tests; design.md documents the rule and the Edit trade-off. End the message with the line "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>". Do not push.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && grep -c 'U+FFFD' docs/design.md  [HEAD=0 EXPECT==1]</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run pytest -q</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run ruff check .</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run ruff format --check .</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && uv run mypy src</automated>
    <automated>cd /Users/keelthebananapeel/unrm-b && git show --stat --format=%B HEAD  [EXPECT: 3 files (docs/design.md, src/unrm/engine/records.py, tests/engine/test_redteam.py); last message line is the Co-Authored-By line]</automated>
  </verify>
  <done>design.md has exactly one U+FFFD bullet in section 2.3; all four gates are green; one commit with the three files and the Co-Authored-By trailer exists on fix/bugs-8-22; nothing was pushed.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| transcript text -> version labels | the originalFile/content strings in a log are untrusted and may be a lossy (U+FFFD) decode of bytes unrm never saw |
| version label -> restore | an EXACT label lets restore write that version's bytes as the true file content |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261216-cif-01 | Tampering | records.py Write branch -> replay originalFile draft | high | mitigate | A Write's originalFile that shows U+FFFD is dropped (base = None), so it can never become an EXACT version whose restore writes EF BF BD in place of the real non-UTF-8 bytes; test_write_with_fffd_stays_exact[lossy] proves it |
| T-261216-cif-02 | Tampering | weakening A's bug-5 safety direction | high | mitigate | Edit/MultiEdit/Read lossy checks, LOSSY_READ, LOSSY_EDIT and _lossy are unchanged; the full test_redteam.py run (incl. test_lossy_edit_is_unknown, test_lossy_read_unknown) must stay green |
| T-261216-cif-03 | Repudiation | dropping a lossy originalFile also drops its "changed outside Claude" warning when the prior exact state differed | low | accept | No label becomes wrong: earlier versions stay true for their time, and the Write is exact. It is the same timeline an older Claude Code Write without originalFile produces; documented here |
| T-261216-cif-04 | Information disclosure | test fixtures | low | mitigate | Only the synthetic strings "caf�,1\n", "caf�,2\n", "one\ntwo\n" are used; no real log content (ground rule 2) |
</threat_model>

<verification>
- Red before the fix: `uv run pytest -q tests/engine/test_redteam.py -k fffd` fails only test_write_with_fffd_stays_exact[lossy].
- Green after: the full `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy src` all pass.
- `git diff HEAD~1 --stat` shows only tests/engine/test_redteam.py, src/unrm/engine/records.py and docs/design.md.
</verification>

<success_criteria>
- A Write whose content contains U+FFFD restores as exact (UTF-8 bytes checked through api.content) for a new file, a file Claude wrote itself, and a file Claude had seen lossily.
- A lossy Write originalFile no longer produces an EXACT version (was red, now green).
- An Edit/MultiEdit that adds U+FFFD through new_string stays exact (pinned).
- A's LOSSY_READ/LOSSY_EDIT behaviour is unchanged, and the Edit trade-off is documented in docs/design.md section 2.3.
- One commit, gates green, not pushed.
</success_criteria>

<output>
Create `.planning/quick/261216-cif-item-18-valid-utf-8-write-edit-text-that-really-contains-u-f/261216-cif-SUMMARY.md` when done. It must include: the red run (which case failed and why), the commit hash, the files touched, and this line for the orchestrator to send window A: "item 18: <hash>; records.py Write branch now drops a lossy (U+FFFD) originalFile, which was emitted as an exact originalFile version (the Write counterpart of bug 5); Edit/MultiEdit/Read lossy rules unchanged; files: src/unrm/engine/records.py, tests/engine/test_redteam.py, docs/design.md".
</output>
