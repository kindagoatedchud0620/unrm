---
phase: quick-261216-cih
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - README.md
autonomous: true
requirements:
  - "HANDOFF item 20 (fix-plan 27: what isn't restored)"

must_haves:
  truths:
    - "README.md has exactly one `## What unrm does not restore` section, placed right after `## Honest limits` and before `## Accuracy`"
    - "The section names four things: file mode and exec bit, modification time, symlinks, empty folders"
    - "Every sentence in it matches the code: new files get the umask default (usually 0644, never +x); a --force overwrite keeps the replaced file's mode; no mtime is set; no symlink is ever created; folders are made only as parents of restored files"
    - "The section stays short (at most 8 non-empty lines) and holds no real log content"
  artifacts:
    - path: README.md
      provides: "## What unrm does not restore section"
  key_links:
    - from: README.md
      to: src/unrm/cli/safety.py
      via: "_write_tmp opens new files with mode 0o666 (umask applies); _overwrite chmods the temp file to the replaced file's S_IMODE; no os.utime / os.symlink anywhere in src"
---

<objective>
Add one short README section, "What unrm does not restore", that lists file mode and exec bit, mtime, symlinks and empty folders. The user decided "document only" (fix-plan Decisions: "Exec bit: document only"), so no code changes.

Purpose: users who restore a script or a project tree should know up front what they must fix by hand. CLAUDE.md rule 8 says README claims must be true of the code, so the wording below follows what `src/unrm/cli/safety.py` really does, not the shorthand "restores are 0644".
Output: README.md with the new section, one commit.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@CLAUDE.md
@HANDOFF.md
@README.md

Facts checked by the planner on the current tree (HEAD d4d19b1). Re-check them in one pass before writing; if any differs, write what the code does and say so in the summary.

- New files: `_write_tmp` in src/unrm/cli/safety.py opens the temp file with `os.open(..., 0o666)` and `_write_new` links or renames it into place. There is no chmod on this path, so the mode is 0o666 minus the umask: 0644 with the usual 022 umask, and never executable.
- `--force` overwrite: `_overwrite` calls `os.chmod(tmp, stat.S_IMODE(st.st_mode))` from the file being replaced before `os.replace`. So an overwritten file keeps its old mode, exec bit included. red-team.md line 204 saw this too (mode 0640 kept).
- mtime: `grep -rn utime src/` finds nothing. A restored file's mtime is the time unrm wrote it.
- Symlinks: `grep -rn os.symlink src/` finds nothing. Every restore is a regular file opened with O_EXCL|O_NOFOLLOW, and symlinks inside the output folder are refused (README Safety section).
- Empty folders: `mkdir` is in the harmless-commands list in src/unrm/engine/bash.py, so it is never tracked. Folders are created only by the dir walk that opens the parents of a restored file.
- No RT entry covers this item. Its source is fix-plan.md item 27 ("What isn't restored: ..."), under Phase 5, which isn't ours to tick. Sibling 261216-cik owns the fix-plan.md edits in this batch, so this plan leaves docs/review/ alone.
</context>

<tasks>

<task type="auto">
  <name>Task 1: Add the "What unrm does not restore" section to README.md and commit</name>
  <files>README.md</files>
  <action>
Docs only, per the user's "document only" decision for item 20. Change no source or test files.

1. In one pass, re-check the facts in the context block: grep src/ for `utime`, `os.symlink` and `chmod`, and read `_write_tmp` and `_overwrite` in src/unrm/cli/safety.py.

2. Insert a new level-2 section in README.md right after the `## Honest limits` section's last bullet ("Images and other binary files are listed, ...") and before `## Accuracy`, with one blank line on each side. Heading, exactly: `## What unrm does not restore`. Match the README's existing style: a one-line intro, then bold-lead bullets. Suggested text (keep the facts, light rewording is fine):
   - Intro: "unrm rebuilds what a file contained. It does not bring back:"
   - "**File mode and the exec bit.** New files get your umask's default mode, usually `0644`, so a restored script needs `chmod +x` again. A `--force` overwrite keeps the mode of the file it replaces."
   - "**Modification times.** A restored file is dated when unrm wrote it."
   - "**Symlinks.** unrm never creates links. Every restore is a regular file."
   - "**Empty folders.** Folders are created only to hold restored files."

3. Keep it short: at most 8 non-empty lines under the heading. Don't write a flat "restores are 0644" (rule 8: the umask decides the mode, and --force keeps the old one). No real paths or log content (rule 2). Don't edit docs/review/fix-plan.md or red-team.md (see the context block).

4. Run the four gates as separate commands and make sure each passes: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`.

5. Stage README.md only (`git add README.md`) and make one commit on fix/bugs-8-22, for example subject `docs(readme): add "What unrm does not restore" (item 20)`, with the message ending in the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Don't push. Leave `.planning/` files to the batch orchestrator.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm-b && T='## What unrm does not restore' && S=$(awk -v t="$T" '$0==t{f=1;next} /^## /{f=0} f' README.md) && [ "$(grep -c -x "$T" README.md)" = 1 ] && [ "$(awk '$0=="## Honest limits"{p=1;next} p && /^## /{print;exit}' README.md)" = "$T" ] && [ "$(awk -v t="$T" '$0==t{p=1;next} p && /^## /{print;exit}' README.md)" = '## Accuracy' ] && grep -q '0644' <<<"$S" && grep -q 'umask' <<<"$S" && grep -q -- '--force' <<<"$S" && grep -qi 'modification time\|mtime' <<<"$S" && grep -qi 'symlink' <<<"$S" && grep -qi 'empty folder' <<<"$S" && N=$(grep -c . <<<"$S") && [ "$N" -ge 5 ] && [ "$N" -le 8 ] && echo OK</automated>
    Gate baselines, measured on HEAD d4d19b1: heading count [HEAD=0 EXPECT==1]; next h2 after Honest limits [HEAD=Accuracy EXPECT=What unrm does not restore]; non-empty lines in the section, intro plus four bullets [HEAD=0 EXPECT>=5], capped at 8 to keep it short; total h2 headings [HEAD=10 EXPECT==11]. The whole command fails at HEAD and prints OK on a scratch copy with the suggested text inserted.
  </verify>
  <done>README.md has the section between Honest limits and Accuracy. Every claim in it matches safety.py (umask default, usually 0644; --force keeps the old mode; no utime; no symlink; parent folders only). The verify command prints OK, pytest, ruff check, ruff format --check and mypy all pass, and one commit touching only README.md ends with the Co-Authored-By line. Nothing is pushed.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| repo docs -> users | README claims shape what users expect after a restore |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261216-cih-01 | Information disclosure | README.md | medium | mitigate | No real paths or transcript content in the section (rule 2). Generic wording only. |
| T-261216-cih-02 | Repudiation (false claim) | README.md | low | mitigate | Every sentence checked against safety.py before writing (rule 8). No flat "0644" claim; the umask and the --force mode-keeping behavior are both stated. |
| T-261216-cih-SC | Tampering | package installs | low | accept | No package installs in this plan. |
</threat_model>

<verification>
- The automated check above prints OK.
- `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy src` all pass.
- `git show --stat HEAD` lists README.md only, and the message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
</verification>

<success_criteria>
A reader of README.md can see in one short section that unrm does not restore file mode or the exec bit, modification times, symlinks or empty folders, and every statement there is true of the current code.
</success_criteria>

<output>
Create `.planning/quick/261216-cih-item-20-add-a-short-readme-section-titled-what-unrm-does-not/261216-cih-SUMMARY.md` when done
</output>
