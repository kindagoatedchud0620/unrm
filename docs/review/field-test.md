# Field test: unrm on real logs (main @ c28cfc1)

The tester used the CLI the way a user would right after losing files, against one developer's real `~/.claude`. The logs were only read. The tester worked from the README and `--help`, and read the source only to confirm a bug once it showed up. Real paths, file names, content and commands are left out of this report. Files are described by category only.

Log set: 146 sessions, 493 transcripts, about 816 MB, 35 days, 15 Claude Code versions, 101 file-history backups referenced but missing.

## What worked

- `doctor`, `list`, `missing`, `show`, `restore`, `verify` all ran without a crash. Every `--json` output parsed. `list` and `missing` have the same 12 keys. `show` adds `restore_version` and `timeline`. The global and per-command `--json` give the same output.
- **The 11 sample restores were correct.** The sample covered a `.py` from Write, a `.json` (stale), an empty `.md` from an empty heredoc (correct: the command really wrote an empty file), a `.yml` from `cp`, a `.py` removed by `rm -rf` (stale), a `.py` moved by `git mv` (stale, 93 versions), a partial `.txt`, a stale `.py`, a `.png`, a heredoc `.py` and a heredoc `.mjs`. Each of the 9 that were written matched `api.content` byte for byte. Every `.py` passed `py_compile`, the `.json` parsed and the `.mjs` passed `node --check`. No file kept line-number prefixes. Each label matched the source the engine chose.
- The partial file was skipped by default. With `--yes-partial` it was written as `<name>.unrm-partial` with a `⟪unrm: lines 1–39 unknown⟫` marker, and the exit code was 4. The binary file was skipped with "no bytes" (exit 1).
- `show --at <mid-timeline>` cut the timeline as expected: 58 to 30 rows, 93 to 47, 5 to 3. The UTC `+00:00` timestamps that `--json` prints are accepted back as input.
- **Restoring a whole deleted folder worked.** It held 24 files, 22 of them exact. The folder path and `dir/*` gave the same plan. `--to` wrote 22 files. Running it again skipped all 24 ("exists; --force to overwrite", exit 1).
- **The safety checks held.** `--in-place` into an empty fake project wrote nothing (exit 1). `--in-place` without `--project` gives exit 2. `--in-place` combined with `--to` is refused. `--force` without a terminal gives exit 3.
- All documented time formats worked: `YYYY-MM-DD`, naive ISO, `Z`, `+02:00`, `"YYYY-MM-DD HH:MM"`, `30m`, `3h`, `2d`, `1w`. Bad input (`yesterday`, `1y`, month 13) gives exit 2 with a clear message. `--before` also works on `missing`.
- **TUI** (driven with Textual Pilot): the scan took 1.9 s and loaded 1815 rows. `m` showed 562 missing files, the `*.py` search worked, the timeline (26 versions) and the diff pane both worked, marking 2 files with space worked, and `r` then `y` wrote both files into a fresh `./unrm-restored/<ts>/`. Both were byte-equal to the engine's output.
- `verify`: 608 of 610 exact (99.7%). This is in line with the README.

## Bugs and confusing behaviour

| # | Severity | What | Repro shape |
|---|---|---|---|
| 1 | Medium | `--glob NAME` with no wildcard matches nothing, even though the help says "Path or basename glob". `--glob '*/name'` and `'**/name'` also return 0. Only `'*name'` works. A plain name is taken as a path relative to the current folder, and a glob containing `/` is joined to the current folder. | `unrm list --glob README.md` returns 0 rows, while `unrm show README.md` finds 17 matches. |
| 2 | Medium | `list` and `missing` show `changed` for 308 files whose bytes on disk equal the best exact version. `verify` counts the same files as "still equal" (307). The two commands contradict each other. | Any file that is stale but unchanged on disk. |
| 3 | Medium | The removing command is printed in full: in the `missing` "removed" column, in the `show` header and in the timeline notes. The median command is 828 characters and the longest is about 9.8k: multi-line scripts with `\x0a`, in rows up to 1000 columns wide. The command takes over the screen and prints large chunks of script text. | `unrm show <file removed by a compound command that contains a python heredoc>` |
| 4 | Medium | `missing` lists 562 files, and 332 of them (59%) have nothing to rebuild. Their `best` column shows `—`, which the README label table doesn't mention. 124 of them are only the target of a `cp` from an unknown source, and 95 are binary. There is no way to show only restorable files. | `unrm missing` |
| 5 | Medium | Most files are marked stale: 706 of 1367 exact files (52%), and 175 of 231 exact missing files (76%). The causes are compound commands (`git …`, `uv run`, `npm run build`, `graphify update`, inline python). A user can't tell a real risk from noise. | `unrm missing` |
| 6 | Medium | For a moved file, `show` says "removed by `git mv …`" but never prints where the file went. The JSON has `moved_to`. | `unrm show <file moved by git mv>` |
| 7 | Low | Two restores started in the same second both pick the same folder name. The second fails every file with "output folder: File exists" and exits 3, instead of taking the `-2` suffix. The suffix is chosen at plan time and the folder is created later with `O_EXCL`. No data is lost. | Run `unrm restore X & unrm restore X` |
| 8 | Low | With `--json`, error paths print text to stderr and nothing to stdout. The hint `try: unrm list --glob '*name'` wraps at 80 columns in the middle of the command. | `unrm --json show nosuchfile` |
| 9 | Low | 2 phantom missing entries. Their timeline holds only file-history "did not exist yet" rows, because `realParentDir` pointed to a folder that never held the file after a `cd`. They are noise with nothing to restore. | Found by checking `missing` |
| 10 | Low | 1 `verify` mismatch on a file restored from a `cp`. The file's mtime on disk is older than the `cp` event, so the `cp` probably never took effect (it was inside a compound command), but unrm assumed it succeeded. Not fully traced. | Shown in `verify` |
| 11 | Low | The first cold `doctor` took 8.0 s (about 1.9 s warm). The Claude Code versions are listed unsorted. | `unrm doctor` |
| 12 | Low | The help epilogs wrap oddly ("write / error", "mirrors each / file's"). `--help` shows a `<bool>` metavar. | `unrm --help` |
| 13 | Low | There is no `--version`, so a user can't report which version they ran. | `unrm --version` gives exit 2 |
| 14 | Low | In the TUI, `m` and `f` both change the missing filter. They share one state, and `f` cycles 562 → 641 → 1815. | TUI |

## Docs gaps

- The README doesn't document any TUI keys. They appear only on the `?` screen inside the app.
- The `—` best label isn't in the label table. The sources `bashEditDiff` and `Bash (untracked write)` appear in the output but not in the README.
- The `-v` counters (`bash_unparsed`, `errored`, `unconfirmed`, `duplicates`, `garbled`) are not explained.
- The `--glob` behaviour (relative path versus basename) is undocumented and differs from what the help says (bug 1).
- The JSON keys are not documented. `show --json` times are in UTC while the tables are in local time.
- Bare `unrm` without a terminal prints `list`. This is undocumented, though sensible.
- Each restore makes a new timestamped folder. After 11 single-file restores the tester had 9 folders.

## Timings (warm, 5 runs; 493 transcripts, ~816 MB)

| command | time |
|---|---|
| list | 2.1 s |
| missing | 2.0 s |
| show (93 versions) | 1.9 s |
| verify | 1.95 s |
| doctor | 1.9 s (8.0 s on the cold first run) |
| TUI scan | 1.9 s |

These agree with the README's 1.8 s claim on 475 transcripts.

## Rival comparison (claude-file-recovery v0.2.0, same logs)

| | unrm | CFR | both | only unrm | only CFR |
|---|---|---|---|---|---|
| files listed | 1792 | 1037 | 1030 | 762 | 7 |
| rebuilt | 1363 (1352 exact, 11 partial) | 878 extracted | 873 | 490 (453 heredoc) | 5 |

The 7 files that only CFR listed:

- 4 come from tool calls that failed (`is_error` set: 2 Writes of a `.example` file, 2 PDF Reads). These are CFR false positives, and unrm is right to skip them.
- 2 differ from an unrm path only in letter case. unrm folds case on macOS, as its README says.
- 1 was written in a live session after unrm's snapshot. A fresh unrm run lists it.

**Byte comparison:** the tester compared all 863 files that both tools rebuild and unrm labels exact.

- 412 agree.
- 451 differ:
  - 375 of them: unrm's output equals the file on disk. CFR kept the tab line-number gutter on 409 Read-based files in total.
  - 1 of them: CFR's output equals the disk and unrm's doesn't. That file had an untracked Bash write followed by Edits. unrm treats the Edits as unknown and restores an older exact version labeled stale. CFR applied the Edits anyway and was lucky. The logs have `originalFile: null`, so unrm can't confirm the state. This is a design trade-off, not a bug.
  - The rest: the file is gone from disk, or neither tool matches it.
