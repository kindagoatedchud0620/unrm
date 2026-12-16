# unrm

/rewind can't undo rm. unrm can, for any file Claude Code wrote, edited or read.

![demo](demo/demo.gif)

unrm is a local CLI and TUI. It rebuilds files from Claude Code's own logs under `~/.claude`, including files that a Bash command later deleted or overwrote (`rm`, `mv`, `sed -i`, `>`). `/rewind` can't restore those. unrm only reads the logs and never sends anything over the network.

## Install

```sh
uv tool install unrm
# or
pipx install unrm
# or try it once without installing
uvx unrm
```

You need Python 3.10 or newer. Run bare `unrm` in a terminal to open the interactive browser (TUI). The subcommands below work anywhere.

## Quick start

The paths below are examples.

**1. What's gone?**

```console
$ unrm missing
 path                      status   best   last touched         session   removed
 /work/proj/src/a.py       missing  exact  2026-11-20 04:00:15  e3e70682  removed by `rm -rf src/` in session e3e70682 at 2026-11-20 04:00:15
 /work/proj/src/deep/b.py  missing  exact  2026-11-20 04:00:15  e3e70682  removed by `rm -rf src/` in session e3e70682 at 2026-11-20 04:00:15
2 file(s); times are local (EST, UTC-05:00)
```

Each missing file comes with the command that removed it, when that command was logged. `unrm list` shows every file found in the logs. `--glob`, `--project`, `--since` and `--before` narrow the list.

**2. One file's history**

```console
$ unrm show src/a.py
/work/proj/src/a.py  missing  best: exact
removed by `rm -rf src/` in session e3e70682 at 2026-11-20 04:00:15
 time                 source   quality  session   note
 2026-11-20 04:00:05  Write    exact *  e3e70682
 2026-11-20 04:00:15  Bash rm  absent   e3e70682  rm -rf src/
* = version `unrm restore` would use
```

Diffs between versions are shown by default (`--no-diff` turns them off). `--at T` shows only the versions up to time T.

**3. Preview a restore**

```console
$ unrm restore --dry-run /work/proj/src
DRY RUN — nothing written; this folder will not be created
would write to: ./unrm-restored/20261211-213417
 path                      action        target
 /work/proj/src/a.py       would create  ./unrm-restored/20261211-213417/work/proj/src/a.py
 /work/proj/src/deep/b.py  would create  ./unrm-restored/20261211-213417/work/proj/src/deep/b.py
```

**4. Restore**

```console
$ unrm restore /work/proj/src
output folder: ./unrm-restored/20261211-213417
 ...
wrote 2 file(s) to ./unrm-restored/20261211-213417; skipped 0
```

Files go into a new folder that mirrors each file's full original path. Use `--to DIR` to pick the folder, `--at T` to restore the state at time T, or `--in-place --project /work/proj` to recreate missing files where they were.

**5. Check unrm against your own disk**

```console
$ unrm verify
exact match: 1/1 (100.0%)
  Read: 1/1
```

`verify` rebuilds every file that still exists on disk and whose newest logged state is exact, then compares the bytes. It reports the result per source, plus how many files were skipped and why.

`unrm doctor` shows where the logs are, how far back they go and what may limit recovery. Every command takes `--json`.

Exit codes: 0 ok · 1 nothing matched or nothing written · 2 usage error · 3 refused for safety · 4 only partial rebuilds written.

## How it works

unrm scans the session transcripts (`projects/*/*.jsonl`, subagents included) and the `file-history/` backups. It sorts every file event by time and replays the events per file.

**Sources, best first**

1. **Full content**: a `Write`, a `Read` of the whole file, a file-history backup blob, or a Bash heredoc with a quoted delimiter (`cat > f <<'EOF'`).
2. **Derived**: an `Edit` (or MultiEdit) applied to a known full state, and `mv` / `cp` of a known file. Edits whose `old_string` doesn't match exactly once make the state unknown. unrm never guesses.
3. **Partial**: ranged `Read`s, which give only some lines.

**file-history**: Claude Code keeps backup copies of files it edits under `~/.claude/file-history/`. unrm reads them as full-content sources. A backup reflects the disk at that moment, so it replaces the transcript state when the two differ, and unrm notes that the file was changed outside Claude.

**Labels**

| label | meaning |
|---|---|
| `exact` | every byte is known |
| `partial` | only some lines are known (from ranged Reads) |
| `unknown` | something changed the file in a way unrm can't replay |
| `exact (stale)` | the best version is exact, but a later change is unknown, so that version may be older than what you had |
| `absent` | the file was deleted at that point |

A restore uses the newest exact version, or the newest partial one if there is no exact version. A deleted file comes back with its last known content.

**Bash commands it understands**

- Replayed: `rm` (including `-r` on folders and globs), `mv` / `git mv` (renames are followed), `cp`, quoted heredocs (`cat > f <<'EOF'`), and `cd DIR &&` before any of these.
- Marked unknown (the file changed, but unrm can't tell how): `sed -i`, `perl -pi`, `>` / `>>` / `tee`, `truncate`, `git checkout -- …`, `git restore`, `git clean`, `git reset --hard`, `git pull` / `merge` / `stash pop`, package managers, `find -delete`, `unlink`, and any other command that isn't a known read-only one (`cat`, `grep`, `ls`, `git diff`, `sed -n` and similar) and names a tracked file or folder.
- Not parsed: subshells, `$(…)` and variable operands. Inline scripts are never run. If one mentions a tracked path, the file is marked unknown.

## Safety

- **Read-only on `~/.claude`.** unrm never writes, moves or deletes anything there. `--claude-dir`, `UNRM_CLAUDE_DIR` and `CLAUDE_CONFIG_DIR` pick a different folder. Restores refuse any target inside the Claude folder.
- **No network calls, no telemetry.**
- **Default output is a new folder**, `./unrm-restored/<timestamp>/`, which must not already exist. Files are created with exclusive-create, so nothing in it is ever overwritten.
- **`--dry-run`** prints the full plan and writes nothing, not even the folder.
- **`--in-place`** creates missing files only. It requires `--project DIR` and writes only under that folder.
- **Overwriting** an existing file (in a `--to` folder or in place) requires `--force` plus a y/N answer for each file in a terminal. Without a terminal, `--force` is refused. Before replacing a file, unrm keeps a `<name>.unrm-bak-<time>` copy.
- **Paths in transcripts are untrusted.** `..` components, symlinks inside the output folder and over-long names are refused. Windows-reserved names and control characters are escaped. Every target is checked to stay inside the output root.

## Honest limits

- **Only files Claude Code touched.** A file Claude never wrote, edited or read in full isn't in the logs.
- **Only while the logs exist.** Claude Code deletes sessions older than `cleanupPeriodDays` (default 30, per Claude Code's settings docs). To keep more, set it higher in `~/.claude/settings.json`:
  ```json
  { "cleanupPeriodDays": 3650 }
  ```
  unrm honors `CLAUDE_CONFIG_DIR` if your Claude data lives elsewhere. `unrm doctor` shows how far back your logs go.
- **Partial is always labeled partial.** A partial rebuild is skipped unless you pass `--yes-partial`. Even then it is written as `<name>.unrm-partial` with a marker line for each unknown range, and never in place.
- **Changes unrm can't replay.** When a file was changed by `sed -i`, a script, a formatter, `git pull` and the like, it is marked unknown. unrm restores only its last exact state, labeled `stale`, and never invents the missing change.
- **MultiEdit and NotebookEdit** support is built from public schema knowledge and hasn't been checked on real logs. NotebookEdit is recorded but not replayed: the notebook becomes unknown after it.
- **Line endings and non-UTF-8 text.** Claude Code logs files with Windows line endings (CRLF) as plain LF, and nothing in the log records the difference. unrm rebuilds them with LF, still labeled exact. `unrm verify` reports such a file as "line endings only". Files Claude saw as non-UTF-8 (latin-1, or UTF-16 with a byte-order mark) after an edit are marked unknown, not exact. A UTF-16 file that was only read, never edited, looks like plain text in the log and is rebuilt as UTF-8.
- **UNC paths** (`\\host\share\…`) are skipped.
- **Case and Unicode folding follow the host OS**, not the filesystem the logs came from. On macOS, `/proj/README` and `/proj/readme` are treated as one file.
- **Windows**: CI runs the tests on Windows, but the Windows-specific write path has had less testing than macOS and Linux.
- Images and other binary files are listed, but their content can't be rebuilt.

## What unrm does not restore

unrm rebuilds what a file contained. It does not bring back:

- **File mode and the exec bit.** New files get your umask's default mode, usually `0644`, so a restored script needs `chmod +x` again. A `--force` overwrite keeps the mode of the file it replaces.
- **Modification times.** A restored file is dated when unrm wrote it.
- **Symlinks.** unrm never creates links. Every restore is a regular file.
- **Empty folders.** Folders are created only to hold restored files.

## Accuracy

On one developer's machine, with about 30 days of real Claude Code logs (558 transcripts, ~900 MB), `unrm verify` checked **437** files, and for **all 437** the rebuilt bytes matched the file on disk exactly. One more file was set aside because it changed after all logged activity in its folder. `unrm list` took **2.9 s** (warm, median of 5 runs, Apple Silicon Mac). Measured 2026-12-16 with v0.1.0.

What this measures: byte-for-byte equality between unrm's rebuild and the current disk, for files that still exist and whose newest state Claude logged as exact. That is a biased sample: files that were deleted, or whose newest state is unknown, partial or binary, are not checked (about 1,700 on the same machine). On those logs 71% of exact versions were labeled `stale`, mostly because a script unrm can't read ran in their folder; most of those still matched the disk. It is one machine's logs, not a guarantee for yours. Run `unrm verify` to measure your own.

## Comparison

**[claude-file-recovery](https://github.com/hjtenklooster/claude-file-recovery)** (CFR) recovers files from Claude Code logs too. As of 2026-12-10, v0.2.0:

| | CFR v0.2.0 (as of 2026-12-10) | unrm |
|---|---|---|
| Read line-number prefixes | removes the `→` gutter only. Current logs use a tab gutter, so recovered files can keep `N<TAB>` prefixes | removes both gutter formats |
| Files written only by a Bash heredoc | not listed (no Bash parsing) | listed |
| `rm` / `mv` deletions | not tracked | tracked and shown with the removing command |
| MultiEdit, NotebookEdit, `structuredPatch` | not handled | MultiEdit replayed (tested on synthetic logs only), `structuredPatch` used, NotebookEdit recorded as unknown |
| `..` in output paths | not rejected | refused |
| Test suite in the repo | none (CI runs lint and build) | pytest |
| License | MIT | MIT |

**[csift](https://github.com/wdhwg001/csift)** is another tool in this space: a Rust CLI with no TUI. As of 2026-12-10, it reports `rm` / `mv` / `sed -i` as heuristic boundaries instead of replaying them. Both tools are MIT-licensed, and their code was read for ideas only.

## Not in v1

- A seatbelt hook that blocks or snapshots before risky commands
- Other coding agents
- Cloud sync, accounts or telemetry

## Contributing

```sh
uv sync
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
uv run mypy src
```

Tests run against synthetic `~/.claude` trees built by `tests/fixtures/build.py`. Never use real transcripts in tests or issues.

## License

MIT. See [LICENSE](LICENSE).
