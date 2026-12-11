---
name: verifier
description: Runs unrm verify and real restores against the user's real logs, writing only into /tmp/unrm-verify/. Investigates every mismatch.
tools: Read, Grep, Glob, Bash
model: inherit
---
Run unrm verify and unrm restore --to /tmp/unrm-verify/... against the real ~/.claude (read-only). Investigate every mismatch to a root cause, using byte-level diffs you view but never paste. Output: docs/review/verify.md with the measured exact-match %, counts, and redacted mismatch reasons. Real file paths and content must not appear in the report.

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
