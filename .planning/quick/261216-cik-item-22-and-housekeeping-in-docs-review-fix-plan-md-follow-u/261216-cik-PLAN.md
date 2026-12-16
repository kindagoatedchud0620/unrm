---
phase: quick-261216-cik
plan: 01
type: execute
wave: 1                     # quick-batch update recomputes this from depends_on
depends_on: ["261216-ci6", "261216-ci7", "261216-ci8"]   # they tick RT-14, RT-34, RT-15 in the same red-team.md; RT-34 sits between RT-33 and RT-35
files_modified:
  - docs/review/red-team.md
  - docs/review/fix-plan.md
autonomous: true
requirements:
  - RT-27
  - RT-28
  - RT-29
  - RT-31
  - RT-33
  - RT-35
  - RT-36
  - HANDOFF item 22

must_haves:
  truths:
    - "RT-27, RT-28, RT-29, RT-31, RT-33, RT-35 and RT-36 are ticked ([x]) in docs/review/red-team.md, and each has one Status sub-bullet that names the commit(s) `git log -E --grep 'RT-<n>([^0-9]|$)'` returns: 70ab5b4, 7275800, 1d8f3a6, dd4ba23, afaab29, 995eeb0 + 5e7b7f2, 6cde00b"
    - "No other RT box changes: RT-14, RT-15, RT-30, RT-34, RT-37 and any line an earlier batch item wrote stay as this item found them"
    - "The last Follow-ups section of docs/review/fix-plan.md ends with two new bullets: 'No cache: deferred, user decision 2026-12-14' and 'Item 17 stale noise: owned by window A (bugs 1-2)'"
    - "One commit on fix/bugs-8-22 touches only those two files (14 added / 7 removed in red-team.md, 2 added in fix-plan.md), ends with the Co-Authored-By line, and is not pushed"
  artifacts:
    - path: docs/review/red-team.md
      provides: "Seven round-4 items ticked, each with a Status line citing its fix commit"
    - path: docs/review/fix-plan.md
      provides: "Two Follow-ups bullets: cache deferral (HANDOFF item 22) and item 17 ownership"
  key_links:
    - from: docs/review/red-team.md
      to: docs/review/fix-plan.md
      via: "Each Status line names the fix-plan item number (1, 3, 4, 5, 7, 8, 13) that fixed the RT"
---

<objective>
Close HANDOFF item 22 and the stale red-team boxes, docs only.

1. Tick the seven round-4 red-team findings that Phases 1-3 fixed (RT-27, 28, 29, 31, 33, 35, 36), each citing its commit.
2. Record in the fix plan's Follow-ups that the cache stays deferred (user decision 2026-12-14) and that item 17's stale noise belongs to window A.

Purpose: red-team.md shows 12 open boxes, 7 of them already fixed. That misleads whoever reads it next (window A, Phase 5 docs).
Output: one docs commit touching docs/review/red-team.md and docs/review/fix-plan.md. No code and no test (docs-only, per the batch constraints).
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@./CLAUDE.md
@./HANDOFF.md
@docs/review/red-team.md
@docs/review/fix-plan.md

Planning-time facts (HEAD d4d19b1, branch fix/bugs-8-22):
- RT to commit map, from `git log --format=%h -E --grep 'RT-<n>([^0-9]|$)'`: RT-27 = 70ab5b4 (fix-plan item 1), RT-28 = 7275800 (item 7), RT-29 = 1d8f3a6 (item 8), RT-31 = dd4ba23 (item 5), RT-33 = afaab29 (item 4), RT-35 = 995eeb0 + 5e7b7f2 (item 3), RT-36 = 6cde00b (item 13). All dated 2026-12-15 in fix-plan.md's "Done" lines.
- House style for a ticked round-4 item (see RT-30, RT-32, RT-38): flip `- [ ]` to `- [x]` on the heading line and add a two-space-indented sub-bullet `  - Status (fix-plan item N, 2026-12-15): fixed ...`.
- At HEAD the only Follow-ups heading is `## Follow-ups found while planning Phase 2`. It is the file's last section, and the file ends with a newline. fix-plan.md already records the cache deferral in the Phase 3 table (#14 "Defer."), in the Phase 3 Done line and under Decisions (2026-12-14), but not in Follow-ups.
- Note: "item 17" here is window B's HANDOFF item 17 (stale noise from the script taint rules). It is not fix-plan #17 (disk equals best is match), so the bullet says so.
</context>

<tasks>

<task type="auto">
  <name>Task 1: Tick RT-27/28/29/31/33/35/36 with their commits and add the two Follow-ups bullets, in one commit</name>
  <files>docs/review/red-team.md, docs/review/fix-plan.md</files>
  <precondition>All eight fix commits are ancestors of HEAD: for each of 70ab5b4 7275800 1d8f3a6 dd4ba23 afaab29 995eeb0 5e7b7f2 6cde00b, `git merge-base --is-ancestor <h> HEAD` exits 0.</precondition>
  <read_first>docs/review/red-team.md lines 223-300 (the "Round 4" section; RT-30, RT-32 and RT-38 show the Status style), docs/review/fix-plan.md (end of file: the Follow-ups section)</read_first>
  <action>
Docs-only HANDOFF item 22 plus housekeeping. Earlier items in this batch (261216-ci6, ci7, ci8 and maybe others) have already edited both files. Edit only the lines named here, and leave every other line as you find it, including RT-14, RT-15, RT-30, RT-34, RT-37 and any Status or Follow-ups lines other items added. Never put real log content in either file (CLAUDE.md rule 2). The texts below come only from commit messages.

Step 1, confirm the map. Run `git log --format='%h %s' -E --grep 'RT-<n>([^0-9]|$)'` for n in 27 28 29 31 33 35 36. It must return the hashes listed in context. If a commit made later in this batch also cites one of these IDs (for example the item-14 TUI commit citing RT-36), add "; follow-up in <hash>" with a few words of what it did to the end of that ID's Status line. Don't add a second line.

Step 2, red-team.md. For each of the seven items, change the leading `- [ ]` on its heading line (the line that starts with that RT id) to `- [x]`, leaving the rest of the heading text unchanged. Then add the Status line below as that item's LAST sub-bullet: two-space indent, directly after its "Test idea" sub-bullet and before the blank line. Exact texts, one line each:
- RT-27: `  - Status (fix-plan item 1, 2026-12-15): fixed in 70ab5b4. Restore creates go through a temp file and a no-replace publish (link, or rename on Windows), so a full disk or Ctrl-C mid-write no longer leaves a partial file under the final name.`
- RT-28: `  - Status (fix-plan item 7, 2026-12-15): fixed in 7275800. cd, pushd, popd and ( ) subshells inside one Bash command are followed; a cwd move the parser can't follow ($VAR, $(...), -, ~user) leaves the cwd unknown instead of guessing. ` then the words env -C dir cmd in backticks, then ` is still not followed (fix-plan Follow-ups).`
- RT-29: `  - Status (fix-plan item 8, 2026-12-15): fixed in 1d8f3a6. The RT-09 bases are keyed by the transcript (Origin.transcript), not the session id, so skew between subagents, or between a subagent and the main thread, is caught.`
- RT-31: `  - Status (fix-plan item 5, 2026-12-15): fixed in dd4ba23. _FRAGMENT is now a run regex plus a filter and _HINT_PATH is anchored, so both are linear; a 1 MB token scans in about 0.1 s.` Put backticks around _FRAGMENT and _HINT_PATH.
- RT-33: `  - Status (fix-plan item 4, 2026-12-15): fixed in afaab29. main() reconfigures stdout and stderr with errors=backslashreplace, and --json falls back to all-ASCII JSON when the stream can't encode it.` Put backticks around main(), errors=backslashreplace and --json.
- RT-35: `  - Status (fix-plan item 3, 2026-12-15): fixed in 995eeb0 and 5e7b7f2. A fresh root whose mkdir loses the race moves on to <ts>-2..-99, and fresh plans never record a root id, so five same-second default restores each land in their own folder.` Put backticks around <ts>-2..-99 so it renders.
- RT-36: `  - Status (fix-plan item 13, 2026-12-15): fixed in 6cde00b. The engine calls the progress callback once per decoded record, so the TUI's cancel check runs mid-transcript and q no longer waits for the current transcript to finish.`
Don't change the round-4 "Counts:" line or any other prose.

Step 3, fix-plan.md, per HANDOFF item 22. Find the last heading in the file that starts with `## Follow-ups`. At HEAD that is `## Follow-ups found while planning Phase 2`. Append two bullets after the last bullet of that section, after any bullets earlier batch items added, and keep the file's trailing newline:
- `- No cache: deferred, user decision 2026-12-14 (fix-plan #14, HANDOFF item 22; see Decisions). Not built; revisit if logs reach several GB.` Skip only this bullet if `grep -c -F 'No cache: deferred, user decision 2026-12-14' docs/review/fix-plan.md` is already 1 or more when you start ("if not there yet"; it is 0 at HEAD).
- `- Item 17 stale noise: owned by window A (bugs 1-2). This is HANDOFF item 17 (over-cautious stale labels from the script taint rules), not fix-plan #17; window B left bash.py alone.` Put backticks around bash.py.

Step 4, gates. Run HANDOFF's four gates as separate commands: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`. A docs-only change can't turn them red. If one is red anyway, an earlier item caused it: stop and report it, and don't commit.

Step 5, commit. Stage exactly the two files by path (`git add docs/review/red-team.md docs/review/fix-plan.md`). Never use `git add -A` or `git add .`: `.planning/quick-batches/` and COORD.md must stay uncommitted. Commit with the subject `docs(review): tick RT-27..36 fixed in Phases 1-3; record item 22 and 17 follow-ups`. In the body, list the RT to commit map from step 1, then a blank line, then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` as the last line. Don't push (CLAUDE.md rule 7). Put the commit hash and the two files in the SUMMARY so window A can be told: item 22, hash, files.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && R=docs/review/red-team.md && F=docs/review/fix-plan.md && test -z "$(for n in 27 28 29 31 33 35 36; do grep -q -E "^- \[x\] RT-$n " $R || echo "unticked RT-$n"; done)" && test "$(grep -c -E '^- \[ \] RT-(27|28|29|31|33|35|36) ' $R)" = 0 && test "$(grep -c -E '^  - Status \(fix-plan item (1|3|4|5|7|8|13), 2026-12-15\): fixed in ' $R)" -ge 7 && test -z "$(for h in 70ab5b4 7275800 1d8f3a6 dd4ba23 afaab29 995eeb0 5e7b7f2 6cde00b; do grep -q $h $R || echo "missing $h"; done)" && grep -q -F 'No cache: deferred, user decision 2026-12-14' $F && grep -q -F 'Item 17 stale noise: owned by window A (bugs 1-2)' $F && test "$(awk '/^## /{s=$0} /No cache: deferred, user decision 2026-12-14|Item 17 stale noise: owned by window A/{print s}' $F | grep -c '^## Follow-ups')" -ge 2 && C=$(git log -1 --format=%h -F --grep 'tick RT-27..36 fixed in Phases 1-3') && test -n "$C" && D=$(git diff --numstat "$C^" "$C") && test "$(printf '%s\n' "$D" | tr '\t' ' ' | tr '\n' ';')" = "2 0 docs/review/fix-plan.md;14 7 docs/review/red-team.md;" && B=$(git log -1 --format=%B "$C") && test "$(printf '%s\n' "$B" | sed '/^$/d' | tail -1)" = "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" && S=$(git status --porcelain docs/) && test -z "$S" && echo OK</automated>
  </verify>
  <acceptance_criteria>
- Each of the seven headings is ticked: `for n in 27 28 29 31 33 35 36; do grep -q -E "^- \[x\] RT-$n " docs/review/red-team.md || echo "unticked RT-$n"; done` prints nothing. [HEAD=7 unticked EXPECT==0 unticked]
- None of the seven is open: `grep -c -E '^- \[ \] RT-(27|28|29|31|33|35|36) ' docs/review/red-team.md` [HEAD=7 EXPECT==0]
- Status lines: `grep -c -E '^  - Status \(fix-plan item (1|3|4|5|7|8|13), 2026-12-15\): fixed in ' docs/review/red-team.md` [HEAD=0 EXPECT>=7]
- Every fix hash is cited: `for h in 70ab5b4 7275800 1d8f3a6 dd4ba23 afaab29 995eeb0 5e7b7f2 6cde00b; do grep -q $h docs/review/red-team.md || echo "missing $h"; done` prints nothing. [HEAD=8 missing EXPECT==0 missing]
- Cache bullet: `grep -c -F 'No cache: deferred, user decision 2026-12-14' docs/review/fix-plan.md` [HEAD=0 EXPECT>=1]
- Item-17 bullet: `grep -c -F 'Item 17 stale noise: owned by window A (bugs 1-2)' docs/review/fix-plan.md` [HEAD=0 EXPECT>=1]
- Both bullets sit under a Follow-ups heading: `awk '/^## /{s=$0} /No cache: deferred, user decision 2026-12-14|Item 17 stale noise: owned by window A/{print s}' docs/review/fix-plan.md | grep -c '^## Follow-ups'` [HEAD=0 EXPECT>=2]
- This item's commit, found by its subject and not by `HEAD~1`, has a numstat of exactly `2 0 docs/review/fix-plan.md` and `14 7 docs/review/red-team.md`. That proves the 7 heading flips, the 7 Status lines and the 2 bullets, and no edits to other items' lines. If the cache bullet was skipped because it already existed, expect `1 0` for fix-plan.md, adjust that one gate, and say why in the SUMMARY.
  </acceptance_criteria>
  <done>
The seven RT boxes are ticked with commit-cited Status lines, and the two Follow-ups bullets are in place. That is one commit, found by its subject, touching only the two docs files and ending with the Co-Authored-By trailer. Nothing under docs/ is left uncommitted. The four HANDOFF gates passed, and nothing was pushed.
  </done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| repo docs -> public repo | Text committed to docs/review/ may be published later; it must hold no real log content |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261216-cik-01 | Information disclosure | docs/review/red-team.md, docs/review/fix-plan.md | low | mitigate | Every added line is dictated in the action and built only from commit messages and fix-plan text. No paths, commands or content from real ~/.claude logs (CLAUDE.md rule 2) |
| T-261216-cik-02 | Tampering | other items' lines in the same two files | low | mitigate | The numstat gate (14 added / 7 removed, 2 / 0) and the instruction to touch only the seven RT ids and the Follow-ups tail stop this item from rewriting lines earlier batch items wrote |
| T-261216-cik-SC | Tampering | npm/pip/cargo installs | low | accept | No packages are installed; docs-only change |
</threat_model>

<verification>
Run the automated verify line after the commit; it prints OK.
- `git log -1 --stat` shows only the two docs files.
- `git status --porcelain` shows no staged changes left over. `.planning/quick-batches/` may stay untracked.
</verification>

<success_criteria>
red-team.md has no open box for any of the seven RT ids fixed in Phases 1-3, and each cites its fix commit. fix-plan.md's Follow-ups records the cache deferral (HANDOFF item 22) and item 17's owner. One unpushed docs commit on fix/bugs-8-22.
</success_criteria>

<output>
Create `.planning/quick/261216-cik-item-22-and-housekeeping-in-docs-review-fix-plan-md-follow-u/261216-cik-SUMMARY.md` when done. Include the commit hash, the two files, and the RT to commit map as written.
</output>
