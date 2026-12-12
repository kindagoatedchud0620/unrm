# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - unreleased

### Added

- Read-only scanner for Claude Code transcripts (subagents included) and `file-history/` backups under `~/.claude`, `--claude-dir`, `UNRM_CLAUDE_DIR` or `CLAUDE_CONFIG_DIR`.
- Per-file replay of Write, Edit, MultiEdit, whole-file and ranged Read, file-history blobs, and Bash `rm`, `mv`/`git mv`, `cp` and quoted heredocs. Every version is labeled exact, partial, unknown, absent or stale.
- Bash parser that marks files unknown after commands it can't replay (`sed -i`, redirects, `git checkout --`/`restore`/`clean`/`reset --hard`/`pull`, package managers, inline scripts and other non-read-only commands).
- CLI commands `list`, `missing` (alias `deleted`), `show`, `restore`, `verify` and `doctor`, all with `--json`.
- Restore safety layer: a fresh `./unrm-restored/<timestamp>/` by default, `--dry-run`, `--in-place` (missing files only, requires `--project`), `--force` with a per-file confirm and a `.unrm-bak-<time>` copy, partial rebuilds only with `--yes-partial` as `.unrm-partial`, untrusted-path checks, and refusal of any target inside the Claude folder.
- Textual TUI (run bare `unrm`) with search, filters, timeline, diff and restore preview.
- Synthetic fixture generator and pytest suite. CI covers macOS, Linux and Windows on Python 3.10–3.13.
