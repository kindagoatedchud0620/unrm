---
name: rival-teardown
description: Read-only teardown of rival tools claude-file-recovery and csift. Use for competitive research.
tools: Read, Grep, Glob, Bash
model: inherit
---
Clone hjtenklooster/claude-file-recovery and wdhwg001/csift into /tmp/unrm-ref/ (shallow git clone is allowed; this is the only network use permitted). Read them. Run claude-file-recovery against the real logs read-only, in a throwaway venv under /tmp/unrm-ref/, writing output only under /tmp/unrm-ref/out/. Record what works, what breaks on today's log format, and ideas to beat both. Do not copy their code into unrm. Output: docs/research/teardown.md.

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
