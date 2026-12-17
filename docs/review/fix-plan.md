# Fix plan after round-4 review (main @ c28cfc1, 2026-12-14)

Sources, deduplicated:
- **AU**: whole-repo audit (lead).
- **SE**: senior-engineer probe (lead; synthetic logs).
- **RT**: red-team round 4 (`red-team.md` RT-27..38).
- **FT**: field test on real logs (`field-test.md`).
- **FE**: fresh-eyes round 2 (`fresh-eyes.md`).

Rules for every fix:
- Write a failing test first, on synthetic fixtures only.
- Keep the change as small as possible.
- Run full pytest, ruff and mypy before each commit; CI must stay green.
- One commit per item (or per tight group).

## Phase 1: safety and data integrity (blocks any release)

**Done 2026-12-15** (GSD batch 261215-013): items 1-5 in 70ab5b4, 58440f6, 995eeb0 + 5e7b7f2, afaab29, dd4ba23. 385 tests pass. Not pushed yet.

| # | Problem | Fix | Test | Src |
|---|---|---|---|---|
| 1 | Full disk or Ctrl-C mid-write leaves a 0-byte or half file under its real name. A retry then skips it as "exists"; in place, it replaces the missing file with a stub. | `_write_new`: write to `.unrm-tmp-*` in the same folder, fsync, then `os.link(tmp, name)` (fails if `name` exists, like O_EXCL), then unlink tmp. Clean up tmp on any error, which also fixes the leftover temp half of RT-34. | Patch `os.write` to raise ENOSPC: target absent, re-run creates it. | AU, SE#6, RT-27 |
| 2 | `--in-place` writes into the claude dir through a case or Unicode variant (`~/.CLAUDE/...`, NFD). | Check identity at write time: run `_refuse_in_claude` on each target's parent fd, not only the root. In planning, compare with NFC plus casefold on darwin and win32. | `.CLAUDE` and NFD variants both give `skip`, and nothing is written. | AU, SE#5 |
| 3 | Two default restores in the same second: the second fails every file. | `apply_plan`: when `mkdir(root)` raises FileExistsError for a fresh root, try the next `-N` name, re-planning targets under the new root. | Two plans with the same `now`, applied one after the other, both succeed. | FT, RT-35 |
| 4 | stdout that isn't UTF-8 (cp1252 when redirected) crashes after the files are written: exit 1, empty `--json`. | `main()`: `sys.stdout.reconfigure(errors="backslashreplace")`, and the same for stderr. | Run under `PYTHONIOENCODING=cp1252` with a non-ASCII path: exit 0, valid JSON. | RT-33 |
| 5 | One long token without `.` or `/` in a Bash command makes the scan quadratic (100 KB: 27 s). | Rewrite `_FRAGMENT` and `_HINT_PATH` so they cannot backtrack, or skip tokens over 4 KB (`shortcut:` comment). | A 1 MB token scans in under 1 s. | RT-31 |

## Phase 2: wrong "exact" labels (the worst kind of failure)

**Done 2026-12-15** (GSD batch 261215-d9w): items 6-11 in 5c56162, 7275800, 1d8f3a6, 10aa68f + 7278368, 8b0b8e1, 5f78a8a. 453 tests pass. RT-30 CRLF/UTF-16 half still needs a real Claude Code check.
Item 9 follow-up (script-aware taint, user-approved): plain item 9 dropped real-log disk matches 632 -> 21; known script text now narrows the taint, home-folder runs are shallow, installed tools aren't scripts. Real logs now: match 405, verify 406/405 exact. The remaining gap is project scripts with unknown or folder-walking text, which really may have changed files.

| # | Problem | Fix | Test | Src |
|---|---|---|---|---|
| 6 | `cp -n/--no-clobber/-i/-u/--update/-l` and `mv -n/-i` are treated as overwrites. | When any of these flags is present and the target may exist, mark the target `untracked` (unknown) instead of copying. | Table test: target keeps old bytes, or is unknown; never "exact source bytes". | SE#1 |
| 7 | A cwd change inside one command (`cd x && …`, `pushd x`, `(cd x; …)`) resolves heredoc and redirect targets against the outer folder. That invents exact versions for the wrong files. | Track `cd` and `pushd` within one command line, scoped to the subshell. If a cd target is dynamic, mark the affected targets unknown. | The RT-28 four-file repro rebuilds correctly or as unknown. | RT-28 |
| 8 | The clock-skew check (RT-09) keys on session id, but subagents share the parent's id. | Key it on the transcript file (agent id) instead. | Two subagents with 10 s skew: the result is unknown or stale, not the older exact. | RT-29 |
| 9 | Scripts that write files without naming them (`python fix.py`, `./x.sh`, `bash fmt.sh`, `node gen.js`) leave the files labeled exact. | **Decision needed.** Recommended: an interpreter or `./` executable with a script operand soft-taints the tracked tree under its cwd (the same as `npm run`). | `python fix.py` makes `a.txt` stale. | SE#2, FE |
| 10 | Lossy reads (U+FFFD from non-UTF-8 files) are labeled exact. CRLF and UTF-16 may be too (RT-30, unverified). | Read content containing `�` → unknown, with a note. Run RT-30's one-time check on real Claude Code for CRLF and UTF-16. | A fixture read with U+FFFD gives quality unknown. | SE#3, RT-30 |
| 11 | Bare `git clean -fd` isn't detected. | Add `clean` to the repo-wide git ops, unless `-n` or `--dry-run`. | `git clean -fd` taints the files under the cwd. | FE, SE#15 |

## Phase 3: scale

**Done 2026-12-15** (GSD batch 261215-jq6): item 12 in 4243daa (2 MB x 300 edits: scan peak 1.25 GB -> 38 MB, content() 636 MB -> 16 MB; also fixed content() returning the wrong version's bytes after a clock-skew draft), item 13 in 6cde00b (q stops the scan within 1 s). Item 14 deferred as decided. 472 tests pass; real logs unchanged (410 match, 803 rebuilt versions hash-checked, 0 bad).

| # | Problem | Fix | Test | Src |
|---|---|---|---|---|
| 12 | Memory = edits × file size: 2 MB × 300 edits uses 1.3 GB. | `_record` builds bytes and a sha for every draft. Instead, hash and drop them, keeping bytes only for `best`. Drafts keep only the current state text, not every old state. `content()` already replays on demand. | tracemalloc on the 2 MB × 300 fixture: peak under 100 MB. | AU, RT-32 |
| 13 | Quitting the TUI hangs until the current transcript finishes scanning. | Check worker cancellation inside the per-file loop (the progress callback). | A Pilot test where pressing `q` during the scan exits in under 1 s. | RT-36 |
| 14 | No cache: every command rescans (2 s warm, 8 s cold `doctor`). | **Defer.** This is fine at today's log sizes; revisit if logs reach several GB. | — | SE#13, FT |

## Phase 4: finding files and output

**Done 2026-12-15** (GSD batch 261215-vtu): items 15-16 in 4cf416e (also fixed --in-place refusing files under /tmp or a symlinked folder), 17 in ff9e263, 18-20 in fe0f230, 21-23 in f0ca095 (no help-width setting: it has no effect on Typer's Rich help, so the strings were fixed instead; root-level usage errors keep Typer's stderr box). 555 tests pass. Real logs: list match 977 = verify exact 416 + stale match 561; `missing --restorable` 254 of 625 rows. Docs now out of date (Phase 5): design.md §2.7 MATCH definition, README label table (add `match (stale)`), field-test FT#2, and the earlier 'match 405/410' notes here.

| # | Problem | Fix | Test | Src |
|---|---|---|---|---|
| 15 | User path arguments aren't canonicalized the way log paths are. `/private/tmp` and symlinked folders break relative args and `--project .`. | Run `_keys()` and `--project` through `paths.canon`, and also try `realpath` and `$PWD`. | A fixture in a symlinked folder: `restore x`, `restore src` and `--project .` all match. | SE#7, FE, (launch.md `restore src/`) |
| 16 | `--glob name` without a wildcard, `*/name` and `**/name` match nothing. Folder names aren't suffix-matched, and the hint is wrong. | A glob without a wildcard is an exact basename; make `**/` match zero or more folders; suffix-match folders as well as files; fix the hint. | Parametrized matcher tests. | FT#1, SE#8 |
| 17 | `list` says `changed` when the disk equals the best exact version, and `verify` disagrees. | `_disk`: if the disk bytes equal the best exact version, return MATCH (show "match (stale)" when stale). | A stale fixture whose disk equals best gives `match`. | FT#2 |
| 18 | Full removing commands (median 828 chars) blow up the `missing` and `show` rows. | Shorten to about 60 chars with `…`; print the full command with `-v` and in `--json`. | A snapshot test. | FT#3 |
| 19 | 59% of missing files show `—` (nothing to rebuild) with no way to hide them. | Add `--restorable` to `list` and `missing`, and print a count summary ("332 not rebuildable"). | A filter test. | FT#4 |
| 20 | `show` for a moved file doesn't say where it went. | Print `moved to <path>`. | A CLI test. | FT#5 |
| 21 | `--json` errors print nothing on stdout. | When JSON output is on, errors go to stdout as `{"error": …, "code": n}`. | Each error path gives valid JSON. | SE#9, FT |
| 22 | No `--version`. | Add a Typer version option. | Trivial. | FT |
| 23 | Misleading plan messages; help wraps badly. | Fix the strings; set a help width. | Snapshot. | RT-38, FT |

## Phase 5: docs and claims (after phases 1–4, so the text matches the code)

24. **Install section.** Nothing works today. Say "from a clone: `uv tool install .`" until the package is on PyPI.
25. **Accuracy numbers.**
    - Re-run `verify` and `list` timing at the final commit, and record date, version, transcripts, MB and results in `verify.md`.
    - Put the same numbers in the README.
    - State the selection bias: only files still on disk whose newest version is exact are checked. Deleted, stale and unknown files are not checked.
    - The field run had 608/610 over 493 transcripts / 816 MB, but re-measure after the fixes.
26. **Corrections.**
    - The scripts limit (match decision #9).
    - The `--in-place` contradiction, and the `a` (all) answer in the prompt.
    - A narrower headline (partial reads, binaries, expired logs).
    - Fix the `git clean` claim.
    - Cite the cleanupPeriodDays and /rewind sources (links to Claude Code docs).
27. **Undocumented behavior to document.**
    - The `—` label, the `stale` rate (52% of exact files on real logs) and what it means.
    - TUI keys, `--glob` rules, JSON keys (times are UTC), and the sources `bashEditDiff` and "Bash (untracked write)".
    - What isn't restored: mode and exec bit (restores are 0644), mtime, symlinks, empty folders.
    - The default output lands in the cwd (add `unrm-restored/` to `.gitignore`, or use `--to`).
    - `--force` needs hard links (no exFAT or FAT).
    - `unrm` without a terminal prints `list`.

## Phase 6: CI

28. **Done (72671cf).** Add Python 3.14 and a lowest-direct-deps job (`uv sync --resolution lowest-direct`). (RT-37)

## Investigate (no fix yet)

- FT: 2 phantom file-history entries and 1 unconfirmed `cp` mismatch. Reproduce the shape synthetically first.

## Decisions (user approved all recommendations, 2026-12-14)

- **#9 scripts:** taint the cwd tree, which is safer but makes more files stale, or keep the current behavior and document the gap. Recommended: taint.
- **#14 cache:** defer (recommended) or build now.
- **Restore layout:** keep mirroring full absolute paths (recommended for v0.1), or add `--relative-to <dir>`.
- **Exec bit:** document only (recommended), or restore +x when a logged `chmod +x` is seen.

- **2026-12-17, confirmed by the user:** CLAUDE.md rule 4 as reworded on fix/bugs-8-22 (`--in-place` writes only missing files unless `--force`; each overwrite needs `--force`, a y/N per file in a terminal with `a` = yes to the rest, and keeps a `.unrm-bak-<time>` copy; `--force` without a terminal is refused). The README headline drops the "/rewind can't undo rm" claim.

## Follow-ups found while planning Phase 2

- **Done (d7e3b33).** After a `cd` unrm can't follow (`cd $X`, `cd -`), a later relative overwrite of a tracked file keeps its exact label (T-261215-d9y-05). Needs a match-at-any-depth taint in replay.py.
- **Done (d189837).** An Edit/MultiEdit whose logged `originalFile` or `old_string` already contains U+FFFD can still come out exact (from the item-10 plan).
- **Done (d438e6a).** `env -C dir cmd` is not followed (RT-28 related).
- Item 11 (window B): usage errors honour --json anywhere on the command line (before `--`), including unknown commands (`unrm --json nosuch`) and option errors raised before a command runs. No Typer internals were needed.
- Item 13: a real path the user types now also finds files logged through a symlinked folder (realpath fallback in `commands._lookup`, before the suffix fallback). Not covered: a symlinked file whose name differs from its target, and a last component typed in a different case.
- Item 16 (window B): consecutive `**/` in a glob collapse to one (same matches), so 20 of them in a row run in milliseconds. More than 6 separate `**/` parts is a usage error (exit 2), because each one doubles the fnmatch patterns tried. One regex with `(?:.*/)?` was measured and backtracks worse (0.37 s per deep path at 8 parts).
- Fixed: the TUI restore confirm notes (src/unrm/tui/app.py) now cut the stale-by command to 60 characters like the CLI restore plan (the TUI has no -v) (261216-o58).
- Fixed: restore (261216-cij) and show (261216-o59) share `_PathCommand`, so both usage lines say PATH. A bare `unrm restore` or `unrm show` is a usage error (exit 2) that says what to type. `test_help_has_no_braces` checks every command's `--help`.
- No cache: deferred, user decision 2026-12-14 (fix-plan #14, HANDOFF item 22; see Decisions). Not built; revisit if logs reach several GB.
- Item 17 stale noise: kept by design (decision #9). Measured 2026-12-16: 71% of exact versions are stale, 547 files `match (stale)`; ~300 of those come from scripts whose text isn't logged, ~65 from repo-wide git. Narrowed where safe: known scripts walking a literal glob taint only matches, and `unrm` itself and bare `~` operands no longer taint (61d508d). This is HANDOFF item 17 (over-cautious stale labels from the script taint rules), not fix-plan #17; window B left `bash.py` alone.
