# verify on real logs, round 2 (redacted)

Run: `unrm verify --json` against the default `~/.claude` (read-only), 2026-12-11, main @ 0eb681c, ~748 MB of transcripts (live, still growing).
This report has no file content, real paths or real command text. Command shapes appear as verbs only (`mv $VAR <file>`).
Scripts: `/tmp/unrm-verify/scripts/` (kept; they print only lengths, timestamps, op kinds, verbs and booleans). All other scratch files were deleted.

## Round 3 (final, after fix-plan phases 1–4 and bugs 1–22)

Run: `unrm verify` and `unrm list` against the default `~/.claude` (read-only), 2026-12-16, unrm 0.1.0, main @ de7ef3b plus the CI commit, 558 transcripts / 901 MB, Apple Silicon (arm64). Counts only.

| metric | value |
|---|---|
| checked | 437 |
| exact match | 437 (**100 %**) |
| full-content sources (Write, Read, file-history, Bash heredoc) | 419 / 419 |
| derived sources (Edit, Bash cp) | 18 / 18 |
| set aside: changed after all logged activity in its folder | 1 |
| stale_match (newest unknown, disk still equals best) | 547 |
| exact best versions that are stale | 1089 of 1534 (**71 %**) |
| `unrm list`, warm, median of 5 | **2.9 s** |

Selection bias: only files still on disk whose newest logged version is exact are checked. Skipped: newest unknown 977, missing on disk 685, binary 55, newest partial 4. Deleted, stale and unknown files are not measured, and the stale rate is high because a script whose text unrm can't read taints its whole folder (decision #9): stale means "maybe older than what you had", and most of those files still match.

## Round 1 in brief

527 checked, 98.48 % exact, 0 wrong rebuilds. All 8 mismatches were stale: the disk changed after the last logged version. 5 of those came from logged writers the parser missed (`$VAR` operands, `npm install`, `git merge` ×3), 3 were outside writes. Other findings: 42 % of newest-unknown files still matched disk; `list` median was 2.73 s with one 951 s outlier. Round 2 fixed the $VAR assignments, package managers, repo-wide git, the `stale_match` counter and the `list` speed.

## Totals

| metric | value |
|---|---|
| checked | 504 |
| exact match | 500 (**99.21 %**) |
| full-content sources (Write, Read, file-history, Bash heredoc) | 485 / 487 (**99.59 %**) |
| derived sources (Edit, Bash mv, Bash cp) | 15 / 17 |
| stale_match (newest unknown, disk still equals best) | 212 (221 on a recount a few minutes later, logs growing) |
| rebuilds wrong for the logged moment | **0** |

| source | exact / checked |
|---|---|
| Read | 314 / 315 |
| Write | 95 / 95 |
| file-history | 39 / 40 |
| Bash heredoc | 37 / 37 |
| Edit | 13 / 13 |
| Bash mv | 1 / 1 |
| Bash cp | 1 / 3 |

| skipped reason | count |
|---|---|
| newest is unknown | 548 |
| missing on disk | 393 |
| binary | 47 |
| newest is partial | 4 |
| newest is absent | 1 |

All round-1 engine-bug mismatches (M-01, M-02, M-04..M-06) now verify as exact or are correctly skipped as unknown.

## Mismatches (4)

- V-01 source=Bash cp (a backup copy of Claude Code's own settings file, in a different folder from the projects) cause=**engine bug**. The copy source had been rewritten one step earlier by `jq … > $VAR && mv $VAR <file>`. In this command `$VAR` comes from `VAR=$(mktemp …)`, so the source operand can't be resolved, and `_mv_cp` then drops the whole `mv`: the destination gets no version at all. The settings file kept its old EXACT state, and the later `cp` copied that stale state. evidence: len 1758 vs 2261; disk mtime is 0.03 s before the cp's record ts (so the copy itself is faithful); `bash.parse` gives `cp`, `untrackedtree` ×N, and nothing for the mv destination. repro: `T=$(mktemp); jq . a.json > "$T" && mv "$T" a.json` after an Edit of `a.json`, then `cp a.json a.bak`. Expected: `a.json` and `a.bak` are UNKNOWN. Actual: both EXACT and stale. fix: in `_mv_cp`, when `dst` resolves but a source does not (or is a glob), emit `("untracked", dst, False)` (hard). If `into` is true, emit `("untrackedtree", dst)` instead. Today it only does `unparsed += 1`. The same gap applies to `cp $VAR dst`.
- V-02 source=Bash cp (an earlier backup of the same settings file) cause=legit stale. The source was changed outside the logs between its last logged Edit and the copy (~24 h). The only logged commands in that window are read-only (`jq`, `ls`, `grep`). Claude Code rewrites its own settings file itself (the file's mtime is today). evidence: len 1758 vs 1927; disk mtime is 4 s before the cp's ts. engine_bug=no. Optional fix: treat files under the Claude data folder as volatile (they are written by the app, not by tools) and mark their rebuilds "may be stale".
- V-03 source=file-history (.md) cause=legit stale: same file as round-1 M-03, edited outside Claude Code ~9.8 days after the last version; one space was inserted. engine_bug=no.
- V-04 source=Read (Claude Code background-task `.output`) cause=legit stale: same as round-1 M-08. The file was still growing 6 s after the Read; disk = rebuilt bytes + 4 lines. engine_bug=no. Round-1's optional fix (flag task output files as volatile) is not done.

Summary: 1 engine bug (an `mv` with an unresolved source is dropped entirely), 3 outside writes.

## Over-caution: newest unknown but disk == best

Recount: 221 files. Each one was attributed to the parse rule and command segment that produced its newest UNKNOWN (bash.parse re-run with the record's cwd):

| rule | all 221 | random sample 20 | verbs (all) |
|---|---|---|---|
| repo-wide git (`tree`) | 105 | 8 | `git pull` 67, `git stash pop` 34, `git cherry-pick` 3, `git checkout <branch>` 1 |
| operand is the file itself (`untrackedtree` on a file) | 67 | 4 | `python`/`python3` 41, `uv run python` 8, `timeout …` 7, `node` 6, others 5 |
| RT-03 directory operand | 37 | 7 | `npx tsc --noEmit` 18, `uv run ruff check` (no `--fix`) 11, python in a subshell 5, `uv run python` 3, other 1 |
| redirect / fragment (`untracked`) | 14 | 1 | inline python scripts mostly |

Findings:
- **RT-03 is too aggressive for checkers.** 29 of its 37 files (78 %) come from `tsc --noEmit` and `ruff check` without `--fix`, which never write. `pytest` and `mypy` show up in the full unknown set too. Narrowing: before `_catch_all`, treat as read-only `tsc` with `--noEmit`, `ruff check` without `--fix`/`--unsafe-fixes`, `mypy`, `pytest`, `pyright`, `eslint` without `--fix`, and `prettier --check`. Do this after unwrapping `uv run`, `npx`, `pnpm exec`, `bunx` and `python -m`. Today `uv run X` and `npx X` go straight into the catch-all with `X` as an operand.
- **The script operand of an interpreter is tainted.** `python x.py`, `node x.js`, `bash x.sh` and `uv run python x.py` mark `x.py` itself unknown (67 files, 30 % of the 221). Narrowing: for interpreters (`python*`, `node`, `bash`, `sh`, `zsh`, `ruby`, `deno run`, `tsx`, `bun run`), skip the first non-option operand (the program is read, not written), and keep later operands soft. Also add `timeout` (it takes a duration argument) and `nice` to the wrapper strip.
- **The repo-wide git rule is right but costly.** 101 of 105 come from `git pull` and `git stash pop`, which did not touch these files. The tool result often says so: a cheap narrowing is no taint when the result contains `Already up to date.` or `No stash entries found.`. Better: taint only the paths a merge or pull diffstat lists. None of the 67 pull results here had a recognisable marker (quiet or redirected output), so the cheap version would not have helped in this sample.

## Missing attribution (5) and restores (2)

| ext | removed_by | how the command hits the path | plausible |
|---|---|---|---|
| .md | Bash mv | `mv` of a parent folder (moved_to set) | yes |
| .png | Bash rm | `rm` glob matches the path | yes |
| .py | Bash mv | `mv` with the file as the source (moved_to set) | yes |
| .new | Bash rm | `rm` names the file | yes |
| .png | Bash rm | `rm` glob, but the same command recreated the file, and a Bash command 25 s later made the final change | partly: binary, not restorable; `removed_by` points at a removal that was undone |

Restores (`--to /tmp/unrm-verify/restore-N`, .py and .json): 2/2 written at the mirrored path, mode 0644, byte-equal to `best`. The .py compiles and the .json parses. No `./unrm-restored/` appeared. Both folders were deleted afterwards.

## Timing

- `unrm list --json > /dev/null`, warm, 5 runs: 1.90, 1.89, 1.91, 1.90, 1.86 s. **Median 1.90 s**, under the 2.0 s target, with no outlier (round 1: 2.73 s, one 951 s run).
- `verify --json`: 4.96 s on a single run (first run of the session, not warm).
