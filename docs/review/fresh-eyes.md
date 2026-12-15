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

## Round 2 (docs and claims)

Reviewer: new to the repo, came in from "Claude Code deleted my files". Read README.md, CHANGELOG.md, docs/launch.md, demo/README.md, `unrm --help` and every subcommand's `--help`. Checked every claim against `src/unrm/`, docs/review/verify.md, docs/review/red-team.md and docs/research/teardown.md. Ran Quick start on the synthetic `bash_rm_r` fixture in `/tmp/unrm-fresh2` (`--claude-dir /tmp/unrm-fresh2/tree/.claude`). No network was used, and the real `~/.claude` was not touched. Bash parser claims were checked by calling `unrm.engine.bash.parse(cmd, "/p")` directly.

Verdicts: **OK** = backed. **OVER** = overclaim. **STALE** = out of date, or doesn't match what the tool prints. **UNBACKED** = may be true, but nothing in the repo shows it.

### Claims table: README.md

| # | claim (line) | verdict | evidence |
|---|---|---|---|
| 1 | "unrm can [undo rm], for any file Claude Code wrote, edited or read" (3, also launch X post) | OVER | Ranged Reads give partial only (README 95, 135). Binary files can't be rebuilt (141). Logs expire (130). "any … read" is too broad. |
| 2 | `/rewind` can't restore Bash `rm`/`mv`/`sed -i`/`>` changes (3, 7) | UNBACKED | No doc in the repo cites Claude Code's checkpoint docs. Probably true, but it's the headline, so cite it. |
| 3 | Rebuilds files a Bash command deleted or overwrote (`rm`, `mv`, `sed -i`, `>`) (7) | OK, with nuance | `rm`/`mv` are replayed (bash.py `_rm`, `_mv_cp`). After `sed -i` or `>` the file is marked unknown, and unrm restores the last exact state from *before* the change (probe: `sed -i` → `untrackedtree`, `>` → `untracked`). |
| 4 | "only reads the logs and never sends anything over the network" (7, 120) | OK | No socket/urllib/http/subprocess in src (grep, plus red-team "Network and telemetry"). The engine only opens files read-only: core.py:71, replay.py:80, records.py:175, core.py:335. |
| 5 | `uv tool install unrm` / `pipx install unrm` / `uvx unrm` (12-16; launch 26, 34, 59) | **STALE / broken today** | PROGRESS.md:3 says "Not yet published to PyPI", and release.yml has not run. All three fail today, or worse, install whatever else owns that name on PyPI. The name's availability was not checked (no network). The GitHub repo is private (PROGRESS.md:3), so `git+https` won't work for strangers either. |
| 6 | Python 3.10 or newer (19) | OK | pyproject `requires-python = ">=3.10"`, CI matrix 3.10–3.13 (ci.yml:19). |
| 7 | Bare `unrm` opens the TUI; subcommands work anywhere (19) | OK | commands.py:781/825. Without a TTY, bare `unrm` prints `list` (tested). That fallback isn't documented, which is fine. |
| 8 | Quick start 1 output for `unrm missing` | OK | Same rows, columns and footer on the fixture. |
| 9 | `--glob`, `--project`, `--since`, `--before` narrow the list (35) | OK, with nuance | All exist. Help says `--before` means "View logs as of T", which is a point-in-time view, not a filter. |
| 10 | Quick start 2: `unrm show src/a.py` output | STALE (cosmetic) | Works through the suffix fallback. The real output has an extra `times are local (EST, UTC-05:00)` line after the `removed by` line. |
| 11 | Diffs by default, `--no-diff`, `--at T` (49) | OK | `show --help`. |
| 12 | Quick start 3: dry-run output | STALE (cosmetic) | Real output says `would write to: /abs/path/unrm-restored/<ts>` (absolute, not `./`) and has a `note` column. Banner and `would create` match. |
| 13 | Quick start 4: restore output, `wrote N file(s) …; skipped 0` (65-69) | OK | Fixture: `wrote 2 file(s) to …; skipped 0`, files at mirrored paths. |
| 14 | Restores mirror the full original path; `--to`, `--at`, `--in-place --project` (71) | OK | safety.py:146 `safe_target`, :236-252. |
| 15 | Quick start 5: `verify` output shape (77-81) | OK | commands.py:700-717 (headline, per-source lines, `skipped:` line). The fixture gives `nothing to verify (2 files missing/changed)` with exit 0. |
| 16 | `doctor` shows where the logs are, how far back they go, and limits. Every command takes `--json` (83) | OK | Fixture doctor output. `--json` is on every subcommand's help. |
| 17 | Exit codes 0/1/2/3/4 (85) | OK | commands.py:48 epilog, `_restore_code` :643-653. |
| 18 | Scans `projects/*/*.jsonl`, subagents included, and `file-history/` (89) | OK | discover.py:10-25. |
| 19 | Edit with `old_string` not matching exactly once → unknown (94) | OK, with nuance | replay.py:113-127. `replace_all` legitimately matches many times. |
| 20 | file-history backup replaces the transcript state and notes "changed outside Claude" (97) | OK | replay.py:161. |
| 21 | Labels table, and the restore picks newest exact, else newest partial (101-109) | OK | The fixture shows `exact *`. RT-10 verified fixed (red-team:75). |
| 22 | Replayed: `rm` incl. `-r` and globs, `mv`/`git mv`, `cp`, quoted heredoc, `cd DIR &&` (113) | OK | Probe: `rm -rf src/` → rm, `rm src/*.py` → rmglob, `git mv` → mv, `cp` → cp, `<<'E'` → heredoc quoted=True, `cd sub && rm a.py` → `/p/sub/a.py`. |
| 23 | Marked unknown: `sed -i`, `perl -pi`, `>`/`>>`/`tee`, `truncate`, `git checkout --`, `git restore`, **`git clean`**, `git reset --hard`, `git pull`/`merge`/`stash pop`, package managers, `find -delete`, `unlink`, catch-all (114) | **OVER (git clean)** | Probe: every item taints **except bare `git clean -fd` / `-fdx`, which return no ops at all**. Only `git clean -f <path>` taints. That's the usual way to delete files git doesn't track, which is exactly what Claude-written new files are. They do show as `missing` (the disk check), but with no "removed by" line. |
| 24 | Not parsed: subshells, `$(…)`, variable operands. Inline scripts are never run, and mentioning a tracked path marks it unknown (115) | OK | Probe: `rm $F` → unparsed. `(rm a.py)` → untrackedtree. `python -c 'open("a.py","w")'` → untracked a.py. |
| 25 | Read-only on `~/.claude`. `--claude-dir`, `UNRM_CLAUDE_DIR`, `CLAUDE_CONFIG_DIR` (119) | OK | commands.py:788 (envvar list). Red-team "Round 2 also held" covers `CLAUDE_CONFIG_DIR` and `~` expansion. |
| 26 | Restores refuse any target inside the Claude folder, **in every mode incl. TUI** (119) | OK | Checked when planning (safety.py:256-274), again when applying (:623), and when opening the root by dev/ino (:462-491, :505/:513/:524). The TUI calls `plan_restore(versions, claude_dir=self.claude_dir)` (tui/app.py:375). |
| 27 | Default output is a new folder that must not exist, with exclusive-create (121) | OK | safety.py:244-252 (free name), :541 `os.mkdir`, :426 `O_EXCL\|O_NOFOLLOW`. The TUI always uses the default folder (app.py:375, help text :47). |
| 28 | `--dry-run` writes nothing, not even the folder (122) | OK | commands.py:634 only calls `apply_plan` when not dry-run. On the fixture, the dry-run folder `…233407` was never created. |
| 29 | **`--in-place` creates missing files only** (123) | **OVER / contradicts line 124** | With `--force` + `y`, in-place overwrites (safety.py:318, RT-14, accepted). Line 124 and `restore --help` both say "in place too". Line 123 reads as an absolute promise, and the RT-14 triage said the README "will state this plainly". |
| 30 | `--in-place` requires `--project DIR` and writes only under it (123) | OK | commands.py:580, safety.py:179-197 `_in_place_target`. |
| 31 | Overwrite needs `--force` plus **a y/N answer for each file** in a terminal. Refused without a terminal. Keeps `.unrm-bak-<time>` (124) | OVER (minor) | The prompt is `[y/N/a]`, and `a` approves every remaining file (commands.py:656-675). The TTY refusal (:584) and hard-link backup (safety.py:448) are OK. **TUI**: never overwrites (`confirm=lambda _: False`, app.py:149, no force). |
| 32 | Untrusted paths: `..` refused, symlinks in the output refused, over-long names refused, reserved names and control chars escaped, every target checked to stay in root (125) | OK | safety.py:117 (any `..` → None), :166-176 + `O_NOFOLLOW` walk :397-410, :158 (255 bytes), :75-96 `_escape`, :160 realpath check, re-checked at :622. Red-team "Tried and held". |
| 33 | Only files Claude touched (129) | OK | |
| 34 | `cleanupPeriodDays` default 30 "**per Claude Code's settings docs**" (130) | UNBACKED | log-format.md:335 says "the docs were not checked (no network)". design.md:199 planned a doc lookup, and there's no record it happened. The local evidence (oldest session ≈ 31 days) fits. |
| 35 | `unrm` honors `CLAUDE_CONFIG_DIR` (134) | OK | See #25. |
| 36 | Partial skipped unless `--yes-partial`, written as `.unrm-partial` with a marker per unknown range, never in place (135) | OK | commands.py:626, safety.py:349-360, :279-280, :362-387. If line positions are unknown, a single header marker is used instead. That's close enough. TUI: needs an explicit `p` (app.py:120, RT-25). |
| 37 | "When a file was changed by `sed -i`, **a script**, **a formatter**, `git pull` and the like, it is marked unknown" (136) | **OVER** | Probe: `python x.py`, `uv run python x.py`, `./fmt.sh`, `bash fmt.sh` → **no ops**. A script that rewrites files without naming them on the command line leaves them plain `exact`. The red-team closeout (red-team.md:221) accepted this "leftover" because the README "covers scripts". It doesn't: the README says the opposite. Formatters are caught only when known (`_FORMATTERS`, `_ALWAYS_TREE`). |
| 38 | MultiEdit/NotebookEdit unverified on real logs. NotebookEdit → unknown (137) | OK | records.py:478-485, teardown census (0 MultiEdit). |
| 39 | UNC paths skipped (138) | OK | engine/paths.py:37. |
| 40 | Case and Unicode folding follow the host OS (139) | OK | RT-15, accepted. |
| 41 | Windows CI, with less testing of the write path (140) | OK | ci.yml:18. Red-team "Not covered: … `_walk_lstat`". |
| 42 | Binary files listed but not rebuilt (141) | OK | records.py:504-522. |
| 43 | Accuracy: **575** checked, **99.5%** (572/575), **3 mismatches = outside changes**, full-content **99.6%** (145) | UNBACKED by a review doc | The only source is PROGRESS.md:14, one line. The latest *redacted report* (verify.md) is round 2: 504 checked, 99.21%, full-content 485/487 = 99.59%, and **1 engine bug** (V-01). V-01 is now fixed (probe: `T=$(mktemp); … mv "$T" a.json` → untrackedtree a.json), but the 575 run has no per-source table, mismatch list or commit hash anywhere. CLAUDE.md rule 8 ("README claims must be measured") needs the evidence written down. |
| 44 | `unrm list` **1.8 s**, warm median of 5, over **475 transcripts / ~770 MB**, Apple Silicon (145) | PARTLY UNBACKED | 1.76 s is in PROGRESS.md:15. "475 transcripts" and "~770 MB" appear in no doc (verify.md:3 says ~748 MB). "Measured with v0.1.0" has no commit hash. |
| 45 | "What this measures" paragraph (147) | OK | Matches commands.py:700-717 and api.verify skip reasons. |
| 46 | CFR row: Read gutter (155) | OK | teardown.md:109-110. Ours handles both: records.py:64 `(?:\t\|→)`. |
| 47 | CFR row: heredoc-only files not listed (156) | OK | teardown.md:111. |
| 48 | CFR row: rm/mv not tracked; ours shown with the removing command (157) | OK, with nuance | teardown.md:113. Ours has no attribution for `rm $VAR` or bare `git clean` (see #23). |
| 49 | CFR row: MultiEdit/NotebookEdit/structuredPatch (158) | OK | teardown.md:112. Ours: replay.py:180-189. |
| 50 | CFR row: `..` not rejected (159) | OK | teardown.md:30, :82. It's latent: the teardown found 0 `..` paths in real logs. |
| 51 | CFR row: no test suite; license MIT (160-161) | OK | teardown.md:114, :86. |
| 52 | csift: Rust CLI, no TUI, rm/mv/sed -i as heuristic boundaries, MIT, ideas only (163) | OK | teardown.md:26, :33, :116, :86. Left out, though fair to mention: csift handles MultiEdit/NotebookEdit/structuredPatch more deeply than unrm (teardown.md:18-21, :48). The README never claims otherwise. |
| 53 | Contributing commands and synthetic fixtures (173-180) | OK | ci.yml:31-34, tests/fixtures/build.py. |

### Claims table: docs/launch.md, CHANGELOG.md, demo/README.md

| # | claim | verdict | evidence |
|---|---|---|---|
| L1 | /rewind "only covers Claude's own edit tools" (launch 11, 42) | UNBACKED | Same as #2. |
| L2 | `unrm restore --dry-run src/` and `unrm restore src/` (launch 17-18) | **BROKEN in a common case** | A relative *folder* is resolved with `os.path.abspath` (commands.py:196 `_keys`), and the result is never put through `paths.canon`. On macOS, cwd under `/tmp` or `/var` resolves to `/private/tmp/...`, while log keys are folded to `/tmp/...`. Result: `no file in the logs matches src/`, exit 1 (tested from inside the fixture project). Absolute `/private/tmp/...` arguments fail the same way. The suffix fallback rescues files (`show src/a.py` works) but not folders. On normal `/Users/...` paths this works. |
| L3 | "By default it never overwrites anything"; "never over your files" (launch 20, 48) | OK | Default is a fresh folder (#27). |
| L4 | 575 / 99.5% / 99.6% / 1.8 s (launch 3, 22, 32, 57) | UNBACKED by a review doc | Same as #43/#44. launch.md:3 already says "re-measure … before posting". |
| L5 | "Claude Code deletes sessions after `cleanupPeriodDays` (default 30)" (launch 24, 54) | UNBACKED | Same as #34. |
| L6 | "replay changes made by scripts … Those files are marked unknown/stale" (launch 55) | **OVER** | Same as #37. Scripts run by file name aren't seen. |
| L7 | Install lines and `uvx unrm` (launch 26, 34, 59) | **STALE** | Same as #5. |
| C1 | CHANGELOG: list of commands, safety layer, TUI, CI matrix | OK | Matches help text, ci.yml and safety.py. Bullet 3 lists `git … clean`, which has the same gap as #23. |
| D1 | demo/README: synthetic data only, deletes `/tmp/unrm-demo` at the end, `/private/tmp` folded to `/tmp` | OK | demo.tape (Hide + `rm -rf /tmp/unrm-demo`). Display folding confirmed in the fixture output. The tape sets `TZ=UTC`, so times in the GIF differ from README's EST example. Fine. PROGRESS.md:9 still says "demo tape … not rendered", but demo.gif exists (commit b0c1e06). |
| H1 | `--help` epilog: times, exit codes, retention | OK, with nuance | Present on the root, list, missing, show and restore. `verify --help` and `doctor --help` have no epilog. The leftover `--help <bool>` metavar shows on every command (round-1 M5 only half done). |

### Limits the README is missing (from review docs and probes)

1. **Scripts run by file name are invisible** (`python x.py`, `./fmt.sh`, `bash fmt.sh`). Files they rewrite stay `exact`. Source: red-team.md:221, plus probe.
2. **Bare `git clean -fd` is not seen.** The files show as missing, but with no "removed by" line. `rm $VAR` / `rm $(…)` behave the same way.
3. **Unknown is cautious, and common.** `git pull`, `git stash pop` and `git checkout <branch>` mark every tracked file in the repo unknown, even files they didn't touch (verify.md:57: 105 of 221 over-caution cases). Expect many `exact (stale)` rows, and many files skipped by `verify` (548 "newest is unknown" in round 2).
4. **Files Claude Code itself keeps rewriting** (its own settings, background-task `.output` files) are often stale (verify.md V-02, V-04).
5. **macOS `/tmp`/`/var` paths typed as arguments** (or relative folders under them) don't match (L2). This is a code bug, not really a limit. Fix it rather than document it.

### Ranked fixes (exact replacement text)

1. **Install (README 9-19; launch 26, 34, 59). Blocker.** Replace the code block with:
   ````
   Not on PyPI yet. Until the first release, install from a clone:

   ```sh
   git clone https://github.com/kindagoatedchud0620/unrm
   uv tool install ./unrm      # or: pipx install ./unrm
   ```

   After the PyPI release: `uv tool install unrm`, `pipx install unrm`, or `uvx unrm` to try it once.
   ````
   (The repo must also be public before this works.) In launch.md, add as line 4: `Do not post until \`uv tool install unrm\` works from PyPI and the repo is public.`

2. **Accuracy evidence (README 145; launch 3/22/32/57).** Either append a `## Round 3` section to docs/review/verify.md with the 575-file run (totals, by-source table, the 3 mismatch causes, commit hash, transcript count and size, the 5 timing runs), or fall back to the documented round-2 numbers:
   `On one developer's machine, with about 30 days of real Claude Code logs (~750 MB), \`unrm verify\` checked **504** files. For **99.2%** of them (500 of 504), the rebuilt bytes matched the file on disk exactly. Of the 4 mismatches, 3 were files changed outside Claude Code and 1 was a parser gap that has since been fixed. Counting only full-content sources (Write, whole-file Read, file-history, quoted heredoc), the figure is **99.6%**. \`unrm list\` took **1.9** s (warm, median of 5 runs, Apple Silicon Mac). Measured 2026-12-11.`
   In both cases, drop "475 transcripts" unless it is written down somewhere.

3. **Scripts limit (README 136; launch 55).** Replace with:
   `- **Changes unrm can't replay or can't see.** A file changed by \`sed -i\`, a redirect, \`git pull\`, a known formatter, or an inline script that names it is marked unknown. unrm then restores its last exact state, labeled \`stale\`, and never invents the missing change. A script run by file name (\`python fix.py\`, \`./fmt.sh\`) that rewrites files without naming them on the command line is **not** detected: those files stay labeled \`exact\` with their older content. Run \`unrm verify\` to catch drift on files that still exist.`
   launch.md:55 → `- replay changes made by formatters, \`git pull\` or scripts. Files a command names are marked unknown/stale. A script that rewrites files without naming them isn't seen at all.`

4. **In-place promise (README 123).** Replace with:
   `- **\`--in-place\`** creates missing files only, unless you also pass \`--force\` (see below). It requires \`--project DIR\` and writes only under that folder.`

5. **`git clean` (README 114, CHANGELOG bullet 3).** Either add `clean` to the repo-wide rule in engine/bash.py (`GIT_REPO_WIDE` or `_git_repo_wide`, so bare `git clean` taints `cwd`), or change the README text from `` `git clean`, `` to `` `git clean <path>` (bare `git clean -fd` is not detected; deleted files still show as missing), ``. The code fix is a one-liner and better.

6. **Headline (README 3; launch X post).** Replace with:
   `/rewind can't undo rm. unrm can, for files Claude Code wrote, edited or read in full, as long as its logs still exist.`

7. **Per-file confirm (README 124).** Replace `plus a y/N answer for each file in a terminal` with `plus a confirmation in a terminal (y/N per file, or \`a\` for all remaining)`.

8. **cleanupPeriodDays source (README 130).** Until the doc lookup is recorded in docs/research/log-format.md, replace `(default 30, per Claude Code's settings docs)` with `(default 30; \`unrm doctor\` shows your setting)`.

9. **Relative folder arguments on macOS temp paths (launch 17-18; code).** Run user path arguments through `engine.paths.canon` in `cli/commands.py:_keys` (and in `_matches` for globs), so `/private/tmp/...` and relative folders under it match the folded log keys. Add a test: `restore --dry-run src/` with cwd set to a `/private/tmp` project. Until that's fixed, have launch.md use an absolute path: `unrm restore --dry-run ~/proj/src/`.

10. **Add to Honest limits (README, after 136):**
    `- **Unknown is cautious.** \`git pull\`, \`git stash pop\` and \`git checkout <branch>\` mark every file in the repo unknown, even ones they didn't change, so expect \`exact (stale)\` rows. Files Claude Code itself keeps rewriting (its settings, background task output) are often stale too.`
    `- **Some removals have no "removed by" line.** \`rm $VAR\`, \`rm $(…)\` and bare \`git clean\` aren't parsed. The files still show as missing and can be restored.`

11. **/rewind claim (README 3/7; launch 11/42).** Add one line to docs/research (e.g. log-format.md) that cites the Claude Code checkpointing docs saying Bash changes aren't tracked, so the headline has a source.

12. **Quick start output drift (README 40-60).** Add `times are local (EST, UTC-05:00)` after the `removed by` line in the `show` example. In the dry-run example, show `would write to: /work/unrm-restored/20261211-213417` and absolute targets (or note "paths shortened").

13. **`--before` wording (README 35).** Replace with `` `--glob`, `--project` and `--since` narrow the list; `--before T` shows it as the logs stood at T. ``

14. **Help polish.** Add the shared epilog to `verify` and `doctor`, and hide the `<bool>` metavar on `--help`. Update PROGRESS.md:9 to say the demo GIF is rendered.
