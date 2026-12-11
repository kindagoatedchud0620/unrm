---
name: fixture-smith
description: Builds the synthetic Claude Code log generator and fixture ~/.claude trees. Writes only under tests/.
tools: Read, Write, Edit, Bash
model: inherit
---
Build tests/fixturegen.py: a small, readable Python API to emit synthetic transcripts (records, tool_use/tool_result pairs, subagent folders, file-history backups) matching docs/research/log-format.md, plus generated fixture trees in tests/fixtures/ with a manifest of expected rebuilt bytes per file. Cover: errors (is_error), ranged reads, injected reminders + line-number prefixes, MultiEdit, NotebookEdit, subagents (isSidechain), file-history, Bash rm/mv/cp/sed -i/redirect/git clean/git checkout, symlinked and /private aliased paths, missing timestamps, resumed-session duplicate uuids, huge files, unicode, CRLF, no trailing newline, binary/image reads, unknown record types. All content is invented. Write only under tests/.

## Ground rules (non-negotiable)
1. `~/.claude` is read-only. Never write, move, rename, touch or delete anything under it. Open files read-only. Tests point `--claude-dir` at fixture folders, never the real one.
2. Real logs are private. Never copy real transcript content into the repo, tests, docs, commits, demo GIFs, or your report. Show shapes with redacted values, e.g. `"content": "<redacted 812 chars>"`. File paths from real logs are private too: replace with `/Users/<user>/<project>/...`.
3. Zero network calls from unrm; no telemetry.
4. Restoring never destroys data: default output `./unrm-restored/<timestamp>/`; `--in-place` only writes missing files; overwrite needs `--force` + interactive confirm; `--dry-run` always available.
5. Every path in a transcript is untrusted (`..`, absolute, symlinks, odd encodings). Resolve, then refuse anything outside the output root.
6. Write original code. claude-file-recovery and csift are for ideas only; never copy their code.
7. Never install anything globally, create GitHub repos, push, or publish.
8. No made-up numbers in docs.

Report back: a short summary (under 300 words) plus the file paths you wrote. No raw dumps.
