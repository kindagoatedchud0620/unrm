# verify on real logs (redacted)

Run: `unrm verify --json` against the default `~/.claude` (read-only), 2026-12-11.
The logs were growing during the run (other live sessions), so the numbers differ a little from the first engine run (525/534).
No file content, real paths or command text appear below. Paths are shown as `/Users/<user>/<project>/<ext>`.
Scripts used: `/tmp/unrm-verify/scripts/` (kept; they print only lengths, offsets, timestamps and booleans).

## Totals

| metric | value |
|---|---|
| checked | 527 |
| exact match | 519 (**98.48 %**) |
| full-content sources (Write, Read, file-history, Bash heredoc) | 509 / 516 (**98.64 %**) |
| derived sources (Edit, bashEditDiff, Bash cp) | 10 / 11 (90.9 %) |
| mismatches where the rebuilt bytes were wrong for the logged moment | **0** |
| mismatches where disk changed after the last logged version (disk mtime > version ts) | 8 / 8 |

### By source

| source | exact / checked |
|---|---|
| Read | 331 / 332 |
| Write | 70 / 71 |
| file-history | 66 / 68 |
| Bash heredoc | 42 / 45 |
| Edit | 8 / 8 |
| bashEditDiff | 1 / 1 |
| Bash cp | 1 / 2 |

## Mismatches

Each mismatch is a stale rebuild: the file was rewritten after Claude's last recorded state. `engine_bug=yes` means the logs contain the command that rewrote it, but the engine did not turn that command into an UNKNOWN version. The engine then still treats an old EXACT state as current. If that file is later deleted, `restore` would bring back the old content and label it exact.

- M-01 source=Write path=/Users/\<user\>/\<arena-run\>/.md cause=`sed -i`/`perl -0pi` on an operand given as a shell variable (`F=<path>; sed -i … "$F"`) evidence=len 20163 vs 20245; 194/194 lines; 4 single-line replacements; writer command logged at mtime−1 s; version→mtime +7853 s engine_bug=yes suggested_fix=in `bash.parse`, keep a per-command map of plain `VAR=literal` assignments (bare assignment segments are currently dropped by the env-prefix strip) and substitute `$VAR`/`"${VAR}"` before resolving. At minimum, send assignment values through `_catch_all` when a later segment is not read-only.
- M-02 source=Bash heredoc path=/Users/\<user\>/\<project\>/.json cause=package manager rewrote its manifest (`npm install <pkg>`, which names no file) evidence=len 256 vs 389; +5 lines inserted, nothing else changed; `npm install` logged at mtime−1 s; version→mtime +97 s engine_bug=yes (gap) suggested_fix=treat `npm/pnpm/yarn/bun install|add|remove|uninstall|update`, `uv add|remove`, `poetry add`, `cargo add|rm` as soft-UNTRACKED writers of the manifest + lockfile in the effective cwd (`package.json`, `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `pyproject.toml`, `uv.lock`, `Cargo.toml`, `Cargo.lock`).
- M-03 source=file-history path=/Users/\<user\>/\<project\>/.md cause=legit stale: edited outside Claude Code evidence=len 4704 vs 4705; one space inserted at line 1 col 0; no logged writer mentions the file or its folder in the window; version→mtime +846788 s (~9.8 days) engine_bug=no suggested_fix=none
- M-04 source=Bash cp path=/Users/\<user\>/\<project\>/\<worktree\>/.rs cause=`git merge` in the repo brought in lines that another session had appended in a different worktree evidence=len 2556 vs 4448; disk = rebuilt bytes + 39 appended lines (prefix match); `git merge` logged in an ancestor cwd at mtime−8 s engine_bug=yes (gap) suggested_fix=treat `git merge|rebase|pull|cherry-pick|revert|am|stash pop|stash apply|switch|checkout <branch>|reset --hard` as soft-UNTRACKED for every tracked path under the repo (cwd / `-C`). design §2.5 already lists `git reset --hard` this way, but it isn't implemented; today `GIT_READ_ONLY` misses these and `_catch_all` only marks the branch names.
- M-05 source=Bash heredoc path=/Users/\<user\>/\<this-repo\>/.py cause=`git merge --no-ff` of a worktree branch evidence=len 109 vs 100; 5/5 lines; merge logged at mtime−0.9 s; version→mtime +1968 s engine_bug=yes (gap) suggested_fix=same as M-04
- M-06 source=file-history path=/Users/\<user\>/\<this-repo\>/.py cause=`git merge --no-ff` of a worktree branch where the file was rewritten evidence=len 2414 vs 18228; 74 vs 488 lines; merge logged at mtime−0.9 s; version→mtime +821 s engine_bug=yes (gap) suggested_fix=same as M-04
- M-07 source=Bash heredoc path=/Users/\<user\>/\<this-repo\>/.py cause=inline `python3 - <<EOF` script that globbed a folder and rewrote files; the file is never named literally evidence=len 471 vs 471; one line moved (insert 1 + delete 1); script logged at mtime−1 s; version→mtime +47 s engine_bug=no (only fixable by guessing) suggested_fix=optional: when an inline script body has a write call (`write_text`, `open(..., "w")`) and a glob/`rglob`, mark tracked paths under the folders it names as soft-UNTRACKED, with the warning "may have been changed by an inline script"
- M-08 source=Read path=/tmp/\<claude-task-dir\>/.output cause=legit stale: background-task output file still growing after the Read evidence=len 430 vs 558; disk = rebuilt bytes + 4 lines (prefix match); version→mtime +6 s engine_bug=no suggested_fix=optional: skip or flag Claude Code's own task output files (`/tmp/claude-*/…/tasks/*.output`) as volatile in verify/list

Summary: 0 wrong rebuilds. 5 of 8 come from logged writers that the parser doesn't recognise (two classes: shell-variable operands, and repo-wide or package-manager writers). 3 of 8 are outside writes, or writes that can't be attributed without interpreting a script.

## Skipped-reason review

| reason | count | verdict |
|---|---|---|
| missing on disk | 319 | correct (handled by `missing`/`restore`) |
| newest is unknown | 345 | correct by design, but over-cautious (see below) |
| binary | 47 | correct (image Reads, no bytes) |
| newest is partial | 5 | correct (ranged Reads only, no exact version ever) |
| newest is absent | 1 | correct: a `git mv` moved the file away, and it was recreated outside the logs 42 s later |

UNKNOWN breakdown (recount with the scripts; the live logs gave 353): the newest source is `Bash (untracked write)` for 348, `Bash cp` from an unknown source for 3 (expected) and `bashEditDiff` with no base state for 2 (expected).
- For 150 / 353 (42 %), the last EXACT version is still byte-equal to disk. The R4 catch-all marked them UNKNOWN, but the command didn't actually change them. These files could have been checked. Suggested: in `verify`, report them as a second line ("unknown but matches last exact: N"). In `list`, show disk status MATCH when the bytes are equal even though the newest version is UNKNOWN.
- For 179, the last EXACT version differs from disk, so the UNKNOWN flag was right.
- 24 have no EXACT version at all.
- Minor: for the 2 bashEditDiff cases the note says "did not apply", but the actual reason is "no base state". A clearer note would help users.

## Restore sanity

- `--dry-run` for 5 missing files to a `--to` folder: planned 5 creates, the folder was not created, and no `./unrm-restored/` appeared in the cwd.
- 5 real restores (one `--to /tmp/unrm-verify/restore-N` each; extensions .py ×2, .json, .md, .ts): 5/5 written at the mirrored path, mode 0644, byte-equal to the engine's `best`. Both .py files compile, the .json parses, and the .md/.ts files decode as UTF-8. The restore folders were deleted afterwards.

## removed_by attribution spot-check (6 samples)

| ext | removed_by | how the command hits the path | plausible |
|---|---|---|---|
| .md | Bash mv | `mv` with the full path as source (moved_to set) | yes |
| .png | Bash rm | `rm -rf` on a parent-folder glob | yes |
| .png | Bash rm | same command as above, another file under the glob | yes |
| .ts | Bash mv | `git mv -f … \|\| mv …` relative to cwd (moved_to set) | yes |
| .py | Bash mv | `mv` relative to cwd (moved_to set) | yes |
| .mjs | Bash rm | `rm` with a relative operand (re-parsed with its cwd: rm op hits the path) | yes |

6/6 plausible.

## Timing (`unrm list --json > /dev/null`, warm, ~727 MB of transcripts)

- 5 timed warm runs (`/usr/bin/time -p`): 1.49, 1.75, 2.73, 3.40 and **951.58 s**. **Median 2.73 s**, over the R-speed target of 2.0 s warm.
- A further 8 runs under a stall watchdog took 2–3 s each (1 s resolution), with no stall. Earlier, a separate warm-up run also appeared to take ~15 min.
- The ~16-minute outlier happened in 1 of 14 timed runs and could not be reproduced under the watchdog, so there is no stack sample. Likely suspects: a lazy disk read that blocks (`_read_disk`/`_on_disk` opens every listed path; a FIFO or a file on a stalled mount would block `open()`), or heavy machine contention from parallel agent sessions. Suggested fix: in `_read_disk`, `lstat` first and skip anything that is not `S_ISREG`; open with `O_NONBLOCK`. Worth a follow-up with `sample` attached when it recurs.
- `verify --json`: 1.56 s single warm run.
