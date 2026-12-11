# Fresh-eyes review

Reviewer read design.md, CLAUDE.md, src/unrm/**, every `--help`, and ran the CLI on the `bash_rm_r` fixture (in /tmp/unrm-fresh). The core idea and the safety layer look solid. The problems below are mostly about what the output *claims*. For a recovery tool, that is where trust is won or lost.

## High

**H1. Dry-run output looks the same as a real restore.** `cli/commands.py:358` `_print_plan`, `:448`.
`restore --dry-run` printed `output folder: …/20261211-003012` plus rows saying `create`, and exited 0. A real restore prints exactly the same thing. Nothing says "nothing was written", and the folder it names does not exist. In the other direction, a real restore never says "wrote N files".
*Fix:* on dry-run, print a first line `DRY RUN: nothing written; this folder will not be created` and label the column `would create`. After a real write, print `wrote N file(s) to <root>; skipped M`.

**H2. "best: exact" can be stale, and nothing warns you.** `commands.py:126` `_best_label`, `engine/core.py:215` `version_at`.
`best` is the newest *confirmed EXACT* version, even when later events (sed -i, `>`, an unparsed Bash command, an outside edit) left the file UNKNOWN. In that case `list` still shows `exact`, and `restore` writes the older bytes with an empty note. "Exact" here only means "we knew every byte at some earlier point". It does not mean "this is the file's last content". That is the "wrong exact" failure design §10 calls the worst one.
*Fix:* when `best` is not the last confirmed version, show something like `exact (stale: 1 later change unknown)` in list/show. Also put a note on the restore plan row, e.g. `older than last change (sed -i at T)`.

**H3. `restore` and `show` match paths differently.** `commands.py:253` vs `:411`.
`unrm show a.py` works because it accepts a unique suffix. `unrm restore a.py` prints `nothing in the logs matches` and exits 1. A user who just copied the name out of `show` gets told the file isn't there.
*Fix:* reuse `_find_one`'s suffix fallback in restore for arguments that are not globs. When nothing matches, suggest `unrm list --glob '*a.py'`.

**H4. `restore --at T` before any good version names the wrong version.** `commands.py:419-424`.
When `version_at` returns None, the code falls back to `r.versions[-1]`, which is the *newest* event. With `--at 2020-01-01` the plan said `no bytes for a absent version`. That describes the later `rm`, not 2020, when the file hadn't been created yet. The grammar is also off ("a absent").
*Fix:* use `skip: no version at or before T (first seen <ts>)`. Don't pick a version from after T.

## Medium

**M1. The partial skip contradicts itself.** `commands.py:437-446`. Without `--yes-partial`, partial rebuilds are given `Action.SKIP_NO_CONTENT`, which displays as `skip: nothing rebuildable`. The note next to it says `partial rebuild; pass --yes-partial`. *Fix:* add a `SKIP_PARTIAL` action (`skip: partial (use --yes-partial)`).

**M2. The TUI writes partials and miscounts results.** `tui/app.py:325,116`. The TUI restores `r.best` even when it is PARTIAL, with no `--yes-partial`-style step, so its policy differs from the CLI's. The `Done (N ok…)` count is `len(results) - errs`, so skipped items count as "ok". *Fix:* count only CREATE/OVERWRITE items without an error as ok, and show partial rows as a separate warning.

**M3. Times are shown to the minute, but `--at` needs seconds.** `commands.py:72` `_short`. In the fixture, the Write and the `rm` both show `04:00`. The user can't tell which `--at` value lands between them. `doctor` prints UTC ISO while `list`/`show` print local time, so the three commands disagree. *Fix:* show seconds in `show`, label the timezone once, and use local time everywhere in human output.

**M4. The `verify` headline invites misreading.** `commands.py:511`. `exact match: 0/0 (0.0%)` with exit 1 looks like a failure. It actually means "nothing to check". A mismatch also blends two things: a rebuild error, and the user editing the file after Claude did. *Fix:* when checked = 0, print `nothing to verify (all N files missing/changed)`. Word mismatches as "differs from disk (may be your later edits)".

**M5. Help text never defines its inputs.** Every command says `T` without saying what T is. Bare `unrm` opens a TUI, but the help doesn't say so. Exit codes, the ~30-day log retention, and the fact that partials are skipped by default all go unmentioned. Bool flags render as `<bool>` and `-v` as `<int> [default: 0]`, which suggests they take a value. *Fix:* add an epilog with time formats (`ISO-8601, YYYY-MM-DD, 3h, 2d`), exit codes, and retention. Fix the metavars.

**M6. The design doc contradicts itself.** `docs/design.md` §4.1 rules 4-5 (`$HOME` default, `--in-place-root`), §2.2 (the 2 s skew rule) and §7 (1.5 s) are each overridden by §10 (R9, R6, 2.0 s). Someone reading it cold has to merge the two by hand. *Fix:* fold §10 into the body and delete the superseded text.

**M7. `--project` means two things.** In `list`/`missing` it filters. In `restore` it does not filter. There it only sets the allowed root for `--in-place`, and passing it without `--in-place` silently does nothing. *Fix:* error or warn on `restore --project` without `--in-place`, or make it filter there too. The help should say which.

**M8. `skip: exists` exits 3 ("refused (safety)").** `commands.py:459`. Re-running `restore --to X` printed `exists; --force to overwrite` and exited 3, the same code as a path-traversal refusal. Scripts can't tell the two apart. *Fix:* return 1 (nothing written) for exists-only plans and keep 3 for unsafe paths and the claude dir.

## Low

- **L1** `commands.py:92`: `claude dir not found: X` should add `(set --claude-dir or UNRM_CLAUDE_DIR)`.
- **L2** The `doctor` output is a raw key dump (`cleanup is default: True`, `cleanup period days: —`). Collapse it to one line: `log retention: 30 days (Claude Code default, unverified)`.
- **L3** `doctor -v` scans twice (`commands.py:543`, plus `core.doctor`), and the second scan's output is thrown away except for stats.
- **L4** `moved_to` appears in JSON but not in human output, so `removed by mv a b` never says where the file went. Append `→ <dest>`.
- **L5** The output path mixes `/private/tmp/...` (from `abspath` of the cwd) with `/tmp/...` log paths. Apply the same `/private` alias to the root before display.
- **L6** An empty `list` prints a bare header row. Print `no files match` instead.
- **L7** `engine/replay.py:3-5`: the docstring says PARTIAL is a 3-tuple, but the code uses 4 (`no_nl`).
- **L8** `ScanStats.parsed` is counted but never shown anywhere, so it is dead output.
- **L9** `restore` without `--to` nests the full absolute path (`unrm-restored/<ts>/tmp/unrm-fresh/tree/disk/proj/src/a.py`). That's correct, but surprising. Say so in the help, or print the deepest common directory at the end.
- **L10** The hidden `deleted` alias prints help that says only "Alias for missing." That's fine. But `missing`'s own help advertises the alias while the command list hides it. Pick one.

## What earned trust

- O_EXCL plus a dir_fd/O_NOFOLLOW walk, the claude-dir refusal in every mode, a hard-link backup before overwrite, and `--force` refusing without a TTY. All of these behaved as documented.
- The `removed by \`rm -rf src/\` in session e3e70682` line in `missing` is exactly what a panicked user needs.
- Read-only engine, redacted verify reasons, no network.
