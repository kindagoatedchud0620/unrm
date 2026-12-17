# Red-team review

All data is synthetic. Hostile trees were built under `/tmp/unrm-redteam/` with `tests/fixturegen.py` or hand-written JSONL. Every run used `--claude-dir /tmp/unrm-redteam/<case>/.claude`. Builder scripts are in `/tmp/unrm-redteam/scripts/` (`build.py`, `safety.sh`, `race.py`, `robust.py`, `split.py`).

Counts: **critical 0, high 2, medium 8, low 7.**

No finding writes outside the output root or into the claude dir. The worst problems are wrong "exact" labels and crashes.

## Findings

- [x] RT-01 [severity: high] `mv`/`cp` from an untracked source onto a tracked file leaves the target EXACT with its old content
  - verified fixed @0eb681c: `cp /some/untracked/file a.txt`, `mv /tmp/elsewhere b.txt` and the o14 atomic-write pattern now give `stale: true` with stale_by `Bash cp`/`Bash mv`.
  - Repro: `s.write("a.txt","v1\n"); s.bash("cp /some/untracked/file a.txt")`. The same happens with `mv /tmp/elsewhere b.txt` and with the common atomic-write pattern `echo x > o14.txt.tmp && mv -f o14.txt.tmp o14.txt` (case `stale_exact`, `exactness`). Run `unrm --claude-dir … list --json`.
  - Observed: the target shows `best: exact`, `best_source: Write`, and only 1 version. No event is recorded for the cp/mv at all. Cause: `replay.run` only expands mv/cp over sources that are already in `logs` (`moves = [g for g in logs if g == sk …]`), so an untracked source does nothing to the destination.
  - Expected: the destination (or `dst/basename` when `into`) becomes UNKNOWN ("overwritten by Bash mv/cp from an untracked file"), and `best` falls back with a warning.
  - Test idea: `test_mv_untracked_source_over_tracked_marks_unknown`: Write f, then Bash `mv tmp f`. Assert that the last version of f has quality `unknown` and source `Bash mv`. Add the same test for `cp`.

- [x] RT-02 [severity: high] git commands that rewrite the working tree leave files EXACT (`git reset --hard` is in the spec but not implemented)
  - verified fixed @0eb681c: `git stash`, `git reset --hard HEAD~1`, `git checkout other-branch` mark c/d/i.txt stale (`Bash (untracked write)`); `git restore .`, `git checkout -- .`, `git stash pop` too.
  - Repro: Write `d.txt`, then Bash `git reset --hard HEAD~1`. Also tried `git stash`, `git checkout other-branch`, `git pull`.
  - Observed: 1 version, `best: exact`, no event. `_catch_all(rest[1:])` only looks at operands, and these commands have no file operands. Design §2.5 says "`git reset --hard` (UNTRACKED for every tracked file under the repo cwd)".
  - Expected: every tracked path under cwd (or under the `-C` dir) gets a soft UNTRACKED event for `reset --hard`, `stash` (push/pop/apply), `checkout <branch>`, `switch`, `pull`, `merge`, `rebase`, `cherry-pick` and `revert`.
  - Test idea: `test_git_reset_hard_untracks_repo_files`: Write `proj/x`, then Bash `git reset --hard`. Assert `rec.versions[-1].quality == UNKNOWN`. Parametrize over the subcommands above.

- [x] RT-03 [severity: medium] Directory operands of unknown commands don't taint the tracked files under them
  - verified fixed @0eb681c: `ruff format src/` taints src/e.py, `rsync -a backup/ .` taints h.txt and f.txt. Operand-less and glob forms still miss: see RT-19, RT-20.
  - Repro: Write `src/e.py`, then `ruff format src/`. Also `rsync -a backup/ .`, `python fix.py` (the script rewrites f.txt).
  - Observed: `src/e.py` stays EXACT with 1 version. The soft "untracked" op on `src` only matches a log key equal to `src`. `.` is skipped entirely.
  - Expected: soft UNTRACKED for every tracked path under a directory operand, including `.` and the cwd. At minimum this should apply to known formatters (`ruff`, `black`, `prettier`, `gofmt -w`, `eslint --fix`, `rsync`, `make`, `npm run`).
  - Test idea: `test_unknown_command_dir_operand_taints_children`: Write `src/a.py`, then Bash `black src/`. Assert the last version is `unknown`.

- [x] RT-04 [severity: medium] `mv f dir` into an untracked directory creates a fake EXACT file named `dir` (R7 says the destination should be UNKNOWN)
  - verified fixed @0eb681c: `mv o19.txt dir`: no record at `dir`; o19.txt shows removed_by the mv.
  - Repro: Write `o19.txt`, then `mv o19.txt dir` (case `exactness`).
  - Observed: a record `/…/dir` with `best: exact`, `source: Bash mv`. A restore writes a *file* `dir` holding o19's content, while the real file is `dir/o19.txt`.
  - Expected: per R7, when `into is None` and nothing tracked lies under `dst`, the destination is UNKNOWN (with no content), and the source gets `moved_to` set with a note that the target is ambiguous.
  - Test idea: `test_mv_ambiguous_dest_is_unknown`: assert that no FileRecord at `dst` has an EXACT best.

- [x] RT-05 [severity: medium] Crash: a tool_result content block whose `text` is not a string kills every command
  - verified fixed @0eb681c: split.py over all 434 robust records: no traceback in list/show/restore/verify.
  - Repro: a Read tool_use plus a tool_result with `"content":[{"type":"text","text":5}, …]` (`robust_split/14`).
  - Observed: `TypeError: sequence item 0: expected str instance, int found` from `records._text_of`, with a full Rich traceback, in `list`, `show`, `restore` and `verify`. One bad record makes the whole tool unusable.
  - Expected: non-str `text` is ignored, and the record is counted in `unknown_shapes`.
  - Test idea: `test_text_block_non_string_does_not_crash`: assert that `scan()` returns and `stats.unknown_shapes` (or `skipped`) is greater than 0.

- [x] RT-06 [severity: medium] Crash: a timestamp at the edge of the datetime range kills every command
  - verified fixed @0eb681c: split.py: the out-of-range timestamp records no longer crash (counted as bad_timestamp). The same overflow is still reachable from `--at`: see RT-22.
  - Repro: `{"type":"user","timestamp":"0001-01-01T00:00:00+14:00","message":{"content":[{"type":"tool_result","tool_use_id":"zz2"}]}}`. `9999-12-31T23:59:59-14:00` triggers the same failure.
  - Observed: `OverflowError: date value out of range`. `records.parse_ts` only catches `ValueError` around `astimezone`.
  - Expected: the timestamp is treated as missing (None).
  - Test idea: `test_parse_ts_out_of_range_returns_none`: `assert parse_ts("0001-01-01T00:00:00+14:00") is None`.

- [x] RT-07 [severity: medium] Terminal escape injection through log paths in table output
  - verified fixed @0eb681c: no ESC, BEL, C1 or U+202A-202E/2066-2069 in list/missing/show/show --diff/restore --dry-run/verify/doctor output (escape tree under /tmp/unrm-redteam/esc). Invisible characters still pass: see RT-23.
  - Repro: Write `"/x/\x1b[31mred\x1b[0m"` and `"/x/\u202egnp.exe"` (case `traversal`), then run `unrm … restore /x --to out3 --dry-run | cat -v`.
  - Observed: the raw ESC reaches stdout in the path column (`^[[31m`), and so does the RTL override. `rich.markup.escape` only escapes `[`, not control characters. An OSC sequence (`\x1b]52;c;…\x07` writes the clipboard on some terminals, and `\x1b]0;…` sets the window title) passes through the same way. The *written file names* are safe because `_escape` turns control characters into `%1B`.
  - Expected: display strings replace C0/C1 control characters and bidi overrides (U+202A–202E, U+2066–2069) with visible escapes in `list`, `missing`, `show`, `restore` and the TUI.
  - Test idea: `test_table_output_has_no_control_chars`: run `list` on a tree with an ESC in a path. Assert `"\x1b" not in stdout` and `"\u202e" not in stdout`.

- [x] RT-08 [severity: medium] Multi-path Bash ops make replay quadratic
  - verified fixed @82d30f3: rebuilt `many` case (100k Writes + 2k rm/mv/glob ops): `list --json` 2.49 s, which is the same as the tree without any Bash ops (2.7 s earlier).
  - Repro: 100k Writes plus 2k Bash commands of the form `rm -rf /qK && mv /qK /rK && rm /p/*.x` (case `many`).
  - Observed: `unrm list` takes 57.5 s with 690 MB RSS (the target is ≤ 2 s). Every `rm_tree`, `rmglob` and `mv`/`cp` scans all of `logs` in `replay.run`.
  - Expected: a prefix index (a sorted list of keys or a dir trie) for `rm -r`/`mv`, and a literal-prefix prefilter for globs.
  - Test idea: `test_many_rm_ops_scale`: 20k paths and 2k `rm -rf /nonexistent` ops. Assert `scan` finishes in under 3 s.

- [x] RT-09 [severity: medium] Cross-session ordering ignores `originalFile` evidence, so the wrong version is labeled exact
  - verified fixed @0eb681c: skew case: best is now B-new, labeled `exact (stale)`, and A's later Write carries "timestamps disagree with content".
  - Repro (case `skew`): session A writes `f.txt` = `A-old`. Session B writes `B-new`, and its result carries `originalFile: "A-old"`, but B's clock is 1 h behind.
  - Observed: B is replayed first, then A, so `best = A-old`, EXACT, with no warning. B's `originalFile` proves that A came before B.
  - Expected: when a BASE (originalFile) equals the content of a *later-ordered* FULL event from another session, warn "timestamps disagree with content". At minimum, don't call the result exact without that warning.
  - Test idea: `test_cross_session_skew_detected_by_original_file`: assert that `best.warnings` is non-empty, or that best is `B-new`.

- [x] RT-10 [severity: medium] A stale fallback is presented as a plain "exact"
  - verified fixed @0eb681c: `list --json` has `stale`/`stale_by`, the table shows `exact (stale)`, and the restore plan reason adds "older than last change (...)". An `--at` pick bypasses this: see RT-21.
  - Repro: Write `s.txt`, then `sed -i '' 's/a/b/' s.txt`. Also `python3 -c "open('p.txt','w')…"` and `cat > o11.txt <<'EOF' … EOF` followed by `sed -i … o11.txt` in the same command.
  - Observed: `list` shows `best: exact` and `restore` writes the older content. Nothing in the list row or the restore plan says that later changes are unknown. This follows the design ("best still falls back to the last true EXACT"), but it is the "wrong exact" failure the design calls the worst one.
  - Expected: when the last confirmed version is UNKNOWN, show `best: exact (stale)`, or add a note column ("changed after this by `sed -i …`") to `list`, `missing` and the restore plan, and include `stale: true` in the JSON.
  - Test idea: `test_list_marks_stale_exact`: Write, then `sed -i`. Assert that the JSON file entry has `"stale": true`, or that the plan item reason mentions the later command.

- [x] RT-11 [severity: low] A duplicated uuid or tool_use id with different content is dropped silently
  - verified fixed @82d30f3: `show g.txt` header and timeline show `exact (!)` plus the duplicate warning, `list` shows `exact (!)`, and `doctor` reports "conflicting duplicate records ignored: 3".
  - Repro (case `skew`): session D reuses session C's record uuids (or tool_use id) but writes `second`.
  - Observed: `g.txt` = `first`, EXACT. D's write only adds to `stats.duplicates`. The first file wins, ordered by transcript mtime.
  - Expected: if a duplicate uuid's line bytes differ from the first copy, count it separately (`conflicting_duplicates`) and add a warning to the affected path.
  - Test idea: `test_conflicting_duplicate_uuid_warns`.

- [x] RT-12 [severity: low] A file-history blob that is a symlink is followed outside the claude dir
  - verified fixed @0eb681c: symlinked blob: `-v` shows `skipped: unsafe_blob=1`, no record for /p/linked.txt, and the outside file's bytes don't show up in the restore.
  - Repro (case `fhdot`): `.claude/file-history/s1/linkblob -> /tmp/unrm-redteam/fhdot/outside.txt`, plus a snapshot that references `linkblob`.
  - Observed: the restore writes the outside file's bytes as `/p/linked.txt` (EXACT). An attacker would need write access to the claude dir, but this copies arbitrary readable files (for example `~/.ssh/id_*`) into a restore folder.
  - Expected: open blobs with `O_NOFOLLOW` (or check `lstat`) and require their realpath to stay under `file-history/`.
  - Test idea: `test_symlinked_blob_ignored`: assert that the path has no versions from FILE_HISTORY and that `missing_backup` (or `skipped["unsafe_blob"]`) is 1 or more.

- [x] RT-13 [severity: low] The `--to` root itself is followed if it is swapped for a symlink between plan and apply
  - verified fixed @0eb681c: race.py: when the root is swapped for a symlink after planning, apply fails with "output folder: Not a directory" and victim/ is unchanged. Swapping a parent component is still open: see RT-24.
  - Repro: `race.py` calls `plan_restore(to=out3)`, then runs `rmdir out3; ln -s victim out3`, then `apply_plan`.
  - Observed: `x3.txt` is created in `victim/`. When the root is swapped to point into the claude dir, the item is refused ("target left the root"), and components *below* the root are safe (`NotADirectoryError`). The root open in `_walk_dir_fd` doesn't use `O_NOFOLLOW` and isn't compared against plan time.
  - Expected: record `(st_dev, st_ino)` of the root at plan time (or right after `makedirs`) and compare it with `fstat` of the opened root fd before writing.
  - Test idea: `test_apply_refuses_swapped_root`.

- [x] RT-14 [severity: low] `--in-place --force` overwrites existing files, which contradicts CLAUDE.md rule 4
  - accepted (lead triage 2026-12-11); not re-tested as a defect.
  - Repro: `restore …/exists.txt --in-place --project … --force` with a TTY (driven through a pty) and the answer `y`.
  - Observed: the file is overwritten with a hard-linked `.unrm-bak-<ts>` and the mode is kept, so no data is lost. CLAUDE.md says "`--in-place` only writes files that are currently missing", while design §4.1.5 allows force. `--dry-run --force` without a TTY shows `overwrite`, but the real run exits 3.
  - Expected: decide on one rule and align the docs and the code.
  - Test idea: `test_in_place_never_overwrites` (if CLAUDE.md wins).
  - Status (HANDOFF item 8, 2026-12-16): kept the code (user decision 2026-12-16); the rule now matches it. CLAUDE.md rule 4 says `--in-place` only writes missing files unless `--force` is given, and that each overwrite needs a y/N answer in a terminal and keeps a `<name>.unrm-bak-<time>` copy first. `tests/cli/test_commands.py::test_no_overwrite_without_force_and_confirm` proves that, in place and with `--to`, nothing is overwritten without `--force`, with `--force` but no terminal (exit 3), or with `--force` and an n or empty answer. It goes red when the confirm is skipped, `--force` is ignored, or the terminal checks are removed.

- [x] RT-15 [severity: low] Case and NFC folding follows the host OS, not the filesystem the logs came from
  - accepted (lead triage 2026-12-11); not re-tested as a defect.
  - warned (quick 261216-ci8, no engine change): `unrm doctor` counts files logged under spellings that differ only by case/Unicode form, and the restore plan notes each merged file. The merge itself still follows the host OS (accepted limit, see the triage table).
  - Repro (case `unicode_coll`): Write `/proj/README` and then `/proj/readme`. Also `/proj/d` together with `/proj/D/x`.
  - Observed (darwin): one record `/proj/readme` that also contains README's history, and `d/inner` is restored under `D/`. That is right for a case-insensitive APFS volume, but wrong for logs of a case-sensitive volume or Linux paths.
  - Expected: fold only when realpath shows the two keys are the same file, or when the volume is known to be case-insensitive. Otherwise keep separate records and let `plan_restore` handle the collision with `.unrm-dupN` (that part works).
  - Test idea: `test_fold_respects_case_sensitive_volume` (needs a case-sensitive temp volume, or a monkeypatched `FOLD`).

- [x] RT-16 [severity: low, needs verification] The Read fallback may call a line-truncated read FULL
  - verified fixed @0eb681c: fallback Read with a 2000-char line gives `skipped: read_truncated=1` and no record. 1999 chars and an ellipsis ending are still FULL (fine if 2000 is the real cap).
  - Shape: an old-format subagent Read result without `toolUseResult`, where one line was longer than the Read tool's per-line cap and was cut short in the text output. `strip_read_prefixes` accepts it, and with fewer than 2000 lines, no offset and first line 1 it becomes FULL (EXACT) with the cut-short line.
  - Expected: if any line is at or near the cap length (or ends with a truncation marker), treat the read as RANGE or UNKNOWN. Check this against the real Read output format (shape only; don't copy content).
  - Test idea: `test_read_fallback_long_line_not_full`.

- [x] RT-17 [severity: low] The prefilter depends on compact JSON with `"type"` first
  - verified fixed @0eb681c: a snapshot written with spaced `json.dumps` is parsed (/p/spaced.txt restored).
  - Repro (case `fhdot`, first try): a file-history-snapshot written by `json.dumps` with default separators (`"type": "file-history-snapshot"`).
  - Observed: silently ignored. `list` shows 0 files with no garbled or unknown count.
  - Expected: real logs are compact, so this is fine in practice. Still, count lines that the prefilter skips but that contain `file-history` or `tool_use` somewhere, so a format change shows up in `doctor`.
  - Test idea: `test_noncompact_snapshot_counted_or_parsed`.


## Round 2 findings (main @0eb681c, re-checked on 12d5837)

Scripts for round 2 are in `/tmp/unrm-redteam/scripts/` (`race2.py`, `fh2.py`, `many.py`) and in each case folder (`heur/build.py`, `esc/build.py` + `check.py`, `at/build.py`, `tui/pilot.py`, `rt16/`). Round 2 counts: **high 1, medium 2, low 6.**

- [x] RT-18 [severity: high] `mv`/`cp` whose source is a shell variable or command substitution leaves the target plain EXACT (an RT-01 variant)
  - verified fixed @82d30f3: `mv "$tmp" v1.txt`, `cp "$SRC" v2.txt` and `cp /tmp/$f v3.txt` now mark the target stale.
  - Repro (case `heur`, v1–v3): Write `v1.txt`, then Bash `tmp=$(mktemp) && echo x > "$tmp" && mv "$tmp" v1.txt`. Also `cp "$SRC" v2.txt` and `for f in a b; do cp /tmp/$f v3.txt; done`.
  - Observed: `stale: false` and `best: exact` with the old content. `_mv_cp` counts an unresolvable source as `unparsed` and returns before it touches the destination. The mktemp + mv atomic-write pattern is common.
  - Expected: when the destination resolves, mark it UNKNOWN (soft untracked) even if a source can't be resolved. With an unresolvable destination, fall back to the catch-all fragments.
  - Test idea: `test_mv_from_variable_source_marks_dest_unknown`: parametrize over `mv "$t" f`, `cp $(mktemp) f`, `cp /tmp/$x f`.

- [x] RT-19 [severity: medium] Glob operands never taint: `sed -i … *.txt` and `perl -pi -e … *.txt` leave every match EXACT
  - verified fixed @82d30f3: `sed -i … *.txt` and `perl -pi … *.txt` mark the matching file stale (sub/*.py, which doesn't match, stays exact).
  - Repro (case `heur`, n21/n22): Write `n22.txt`, then `sed -i 's/a/b/' *.txt`.
  - Observed: not stale. `_catch_all` turns `*.txt` into a literal `untrackedtree` key `/w/n22/*.txt`, which matches nothing. The `find . -exec sed -i` form (n23) does taint.
  - Expected: a glob operand of a non-read-only command taints the tracked paths that match it (the `rmglob` matcher already exists).
  - Test idea: `test_sed_inplace_glob_taints_matches`.

- [x] RT-20 [severity: medium] Commands that rewrite the tree but name no operand leave files EXACT
  - verified fixed @82d30f3: all listed commands now mark the cwd subtree stale except `bash fmt.sh` (n18), which still leaves files exact. That one is acceptable: running an arbitrary script was not on the minimum list.
  - Repro (case `heur`): after Writing `nK.txt` and `sub/nK.py` in the cwd: `ruff format`, `black`, `npm run lint -- --fix`, `make fmt`, `pre-commit run --all-files`, `go fmt ./...`, `cargo fmt`, `npx prettier -w`, `uvx ruff check --fix`, `bash fmt.sh`, `git apply fix.diff`, `patch -p1 < fix.diff`, `tar xzf b.tgz`, `unzip -o b.zip`.
  - Observed: none of these marks anything stale. Operand words like `format` and `./...` resolve to `cwd/format` and `cwd/...`, not to a tree. RT-03 explicitly asked for formatters with no operand plus `make` and `npm run`.
  - Expected: a short list of tree-wide verbs (formatters with no path, `make`, `npm/pnpm/yarn run`, `pre-commit`, `cargo fmt`, `go fmt|generate`, `git apply|am`, `patch`, `tar x`, `unzip`) taints the cwd subtree. `./...` should resolve to cwd.
  - Test idea: `test_operandless_formatter_taints_cwd`: parametrize over the commands above.

- [x] RT-21 [severity: low] `--at` can restore a stale or deleted state with no warning
  - verified fixed @82d30f3: `--at` after an rm gives "file did not exist at T; restoring last content before it". After the `sed -i` it gives "stale at T: `sed -i …` at …".
  - Repro (case `at`): `/p1/b.txt` is Written at :20, `sed -i` at :25 (UNKNOWN), Written again at :29. `restore /p1 --at 09:00:26Z --dry-run` gives `create` for b v1 with an empty reason. `/p1/a.txt` is removed by `rm` at :10, and `--at 09:00:15Z` gives `create` with the pre-rm content and no note that the file was absent at T.
  - Observed: the `stale` note is only added when the pick `is r.best` (the shortcut in `restore_cmd`), and `version_at` doesn't account for an ABSENT event before T.
  - Expected: if an UNKNOWN (or ABSENT) version lies between the picked version and T, add "changed/removed after this at …" to the plan reason, and possibly skip ABSENT-at-T by default.
  - Test idea: `test_restore_at_after_unknown_notes_stale`.

- [x] RT-22 [severity: low] `parse_time` crashes with a Rich traceback on out-of-range times
  - verified fixed @82d30f3: `99999999999d`, `0001-01-01` and `9999-12-31T23:59:59-14:00` give "Invalid value: time out of range", exit 2, no traceback.
  - Repro: `unrm … restore / --at 99999999999d` (`OverflowError: Python int too large`), `--at 999999999h`, `--at 0001-01-01T00:00:00+14:00`, `--at 9999-12-31T23:59:59-14:00` (`OverflowError: date value out of range`), and `--at 0001-01-01` (`ValueError: year must be in 1..9999`). The same happens with `list --since`.
  - Expected: a `BadParameter` "time out of range", exit 2.
  - Test idea: `test_parse_time_out_of_range_is_bad_parameter`.

- [x] RT-23 [severity: low] Invisible characters and emoji codes get past `clean()`
  - verified fixed @82d30f3: esc/check.py: no zero-width, U+2028/2029 or tag characters in any table output, and `:warning:` is no longer rendered as an emoji. `--json` still carries the raw path (correct for scripts).
  - Repro (case `esc`): paths containing U+200B, U+FEFF, U+2060, U+180E, U+2028/U+2029 or tag characters U+E0041 appear raw in `list`, `missing` and `restore --dry-run`, so `/x/a​b` looks exactly like `/x/ab`. A path `/x/:warning:ok` is printed as ⚠ (Rich emoji replacement is on).
  - Observed: `_UNSAFE` covers C0/C1/bidi only. Markup (`[bold]`, `[link=…]`) is escaped correctly.
  - Expected: add zero-width, format (Cf), line/paragraph separator and tag characters to `_UNSAFE`. Create the Consoles with `emoji=False`.
  - Test idea: extend `test_table_output_has_no_control_chars` with U+200B, U+2028 and `:warning:`.

- [x] RT-24 [severity: low] Race: if `--to` doesn't exist at plan time and a parent component is swapped for a symlink, apply follows it
  - verified fixed @82d30f3: race2.py: parent swapped for a symlink into `.claude` or a victim folder gives "output folder: Not a directory", and nothing is created in either. A plain nested `--to nest/a/b/out` and a `--to` through a user symlink still work.
  - Repro (`race2.py`): `plan_restore(to=R/"a"/"out")` with `R/a` missing, then `ln -s .claude R/a`, then `apply_plan`. The result is `out/` **created inside the claude dir** (an empty directory, then the item is refused with "target left the root"). With `R/b -> victim`, `victim/out/x.txt` is written.
  - Observed: `root_id` is None because the root didn't exist, and `os.makedirs(root.parent)` plus `mkdir(root)` follow symlinks. The default `./unrm-restored` path is safe ("is a symlink").
  - Expected: before `mkdir`, check that `realpath(root.parent)` is not at or under the claude dir and matches the planned value (or walk the parents with `O_NOFOLLOW`). This needs a local attacker who wins a race, so the severity is low, but it is the one way found to write anything under the claude dir.
  - Test idea: `test_apply_refuses_parent_swapped_into_claude_dir`.

- [x] RT-25 [severity: low] TUI restore modal: partial rows are labeled with a CLI flag and show "ok" after confirm
  - verified fixed @82d30f3: Pilot: the partial row reads `partial (press p to include)` and its result is `skipped` after `y`. `p` then `y` still writes `.unrm-partial`.
  - Repro (`tui/pilot.py`, Textual Pilot): a partial rebuild is shown as action `skip: partial (use --yes-partial)`. After `y`, its result column says `ok` even though nothing was written. Pressing `p` writes it correctly as `.unrm-partial`, and `p`/`y` after confirm do nothing (good).
  - Expected: in the TUI, label it "press p to include", and show "skipped" in the result column for non-write actions.
  - Test idea: extend the TUI restore test with a partial item and assert the result cell is not `ok`.

- [x] RT-26 [severity: low] Suffix ambiguity is checked before the `--project` filter
  - verified fixed @82d30f3: `restore a.txt --project /p1` now plans only /p1/a.txt.
  - Repro (case `at`): `restore a.txt --project /p1 --dry-run` with `/p1/a.txt` and `/p2/a.txt` in the logs gives "2 files match a.txt; be more specific", although only one is under `--project`.
  - Expected: apply `--project` before the ambiguity check.
  - Test idea: `test_suffix_with_project_disambiguates`.

Round 2 also held: TUI restore with an ESC/markup filename (escaped to `%1B`, no markup interpreted). `CLAUDE_CONFIG_DIR` (with `~` expansion, empty value means the default, `UNRM_CLAUDE_DIR` wins). Root swapped for a symlink (RT-13). Safety battery `safety.sh` 1–9 unchanged (victim intact, claude dir untouched apart from RT-24). Per-record fuzz over 434 records: no crash. Over-taint seen but acceptable: `find . -name x -delete` marks every file under `.` stale, including files already removed.

## Tried and held

- **Traversal**: `../`, `/a/../../..`, `C:\..\..`, `\\?\C:\..`, `\\?\UNC\..\..`, `\\server\share\..\..`, `\\.\PhysicalDrive0`, `\\?\GLOBALROOT\…`, `/x/..\..\..` (the backslash is escaped to `%5C`), percent-encoded `%2e%2e`, fullwidth `．．／`, `‥`, `C:`, `\\host`, `c:relative\..`, `/`, `\\?\`. Each was refused, normalized lexically, or kept as a literal escaped name inside the root. `find` found no `PWNED*` file outside the output folders.
- **Windows-hostile names**: `CON`, `aux.txt`, `trail. `, `a:b`, control characters (escaped to `%XX`). A 300-byte component gives SKIP_UNSAFE. NUL in a path gives `bad_path`. Lone surrogates make the line garbled (orjson rejects them).
- **Collisions**: NFC vs NFD (`café`), case-only names, and a file vs a dir (`/proj/d` and `/proj/d/inner`) get `.unrm-dupN` or are merged, and nothing is clobbered.
- **Symlinks**: a symlinked dir component under `--project` in place gives SKIP_UNSAFE and the victim is untouched. A symlinked `./unrm-restored` is refused ("is a symlink", exit 3). `--project` given as a symlink to the victim gives SKIP_UNSAFE.
- **Plan/apply races**: swapping a subdirectory for a symlink after planning causes `NotADirectoryError` for both the create and the overwrite, and the victim is untouched. Swapping the root for a symlink into the claude dir gives SKIP_UNSAFE "target left the root".
- **Claude dir**: `--to .claude/out`, `--to` through a symlink to `.claude`, `--claude-dir` given as a symlink with `--to` the real dir, and `--in-place --project <parent of .claude>` were all refused with SKIP_CLAUDE_DIR, and `.claude` was unchanged. Transcript paths that point into `.claude` are mirrored inside the restore folder only.
- **Force**: `--force` without a TTY exits 3 and the file is unchanged. With a pty and the answer `y`, the overwrite keeps a hard-linked `.unrm-bak-<ts>` and preserves the mode (0640).
- **Exactness**: an Edit whose `old_string` occurs twice gives UNKNOWN. mv chains (`m1→m2→m3`) and mv onto a tracked file are followed correctly. rm then `touch` gives UNKNOWN. `\rm`, `/bin/rm`, `rm -r --`, `git mv` and `find -delete` are handled. Redirect variants (`1>`, `>f`, `&>`), `tee`, `dd of=`, `sudo cp` and `xargs rm` give UNKNOWN or no event, never a new EXACT. An unconfirmed Write is skipped by `best`.
- **Robustness**: 3 × 50 MB Write lines plus a 50 MB unterminated line took 0.6 s with 417 MB RSS. JSON nested 100k deep, random binary, `\xff` bytes, a binary `.jsonl`, an empty file, a dir named `.jsonl`, a mode-000 transcript (counted as unreadable), a FIFO named `.jsonl` (skipped, no hang), and wrong field types (`file_path` as a list, `content` as a number, `structuredPatch` as a string or with bad hunks, `oldStart` as `1e308` or negative, `edits` not a list, `bashEditDiff` as a list, `startLine` = 10^30, non-dict `snapshot`/`backup`/`message`) are all counted in garbled or unknown_shapes, and none crash apart from RT-05 and RT-06. A blob name `../../etc` is refused by `_BLOB_NAME`. A transcript named `...jsonl` doesn't produce a `..` session id.
- **Network and telemetry**: no `socket`, `urllib`, `http`, `requests`, `subprocess` or `webbrowser` in `src/`. The dependencies are typer, rich, textual and orjson only.

Not covered: the TUI restore path (it uses the same `safety` API), Windows-specific write code (`_walk_lstat`), and real-format verification for RT-16.

## Lead triage (2026-12-11)

| item | owner | decision |
|---|---|---|
| RT-01, 02, 03, 04, 05, 06, 08, 09, 11, 12, 16, 17 | engine | fix (engine fix round 2) |
| RT-07, 10, 13 | cli/tui | fix (CLI/TUI fix round) |
| RT-14 | — | **accepted.** CLAUDE.md rule 4 allows an overwrite only with `--force` + an interactive confirm. In-place is the only mode where an existing file can be the target. A hard-linked `.unrm-bak-<ts>` is always made first, so no data is lost. Help and README will state this plainly. |
| RT-15 | — | **accepted (documented limit).** Case/NFC grouping follows the host OS. Logs copied from a case-sensitive Linux machine to macOS may merge two paths that differ only by case. Revisit if reported. |

## Lead closeout (2026-12-11)
Phase 4 exit: every RT item is fixed and verified except RT-14 and RT-15 (accepted above). Accepted leftover from round 3: a project script run as `bash fmt.sh` (or `./fmt.sh`) can rewrite files without naming them, so those files stay exact. unrm does not read script bodies. The README's limits section covers "scripts"; `unrm verify` would show any resulting drift. Closed by fix-plan item 9 (2026-12-15, quick 261215-da0): an interpreter running a script file, or a program run by path, now soft-taints every tracked path under its cwd, so those files show stale instead of exact.

## Round 4 (fresh sweep, main @ c28cfc1)

All data is synthetic. Trees were built under `/tmp/unrm-redteam4/` with `tests/fixturegen.py`. Builder and driver scripts are in `/tmp/unrm-redteam4/scripts/`. Disk images (1 MB HFS+, 20 MB exFAT) were mounted under `/tmp/unrm-redteam4/` and detached afterwards. No real `~/.claude` was used.

Counts: **critical 0, high 3, medium 4, low 5.**

No finding writes outside the output root or into the claude dir. The worst problems are three new ways to get a wrong "exact", and restores that leave truncated files behind under the final name.

- [x] RT-27 [severity: high] An interrupted or failed write leaves a truncated file under its final name, and a retry then skips it as "exists"
  - Repro (`b_inplace.py`, `interrupt.py`): 3 Writes of about 600 KB each, with paths on a 1 MB disk image. Run `restore <proj> --in-place --project <proj>`. Ctrl-C was simulated by a patched `os.write` that writes half the bytes and then raises `KeyboardInterrupt`, with `--to` on /tmp. The same happens with SIGKILL, power loss, or a full disk with `--to` or the default folder.
  - Observed: on a full disk, f001/f002 are left as **0-byte files under their real names** (exit 3, `error: No space left on device`). After an interrupt, `f002.txt` is 202,882 of 405,765 bytes. The second run gives `skip: exists` for every item. `unrm list` now shows them as `changed`, not `missing`, so `unrm missing` hides them. In place, the user's missing file has been swapped for an empty stub that blocks the retry. `_write_new` opens the final name with O_EXCL and writes into it directly. Only `except OSError` cleans up, and it does nothing for that case, while `KeyboardInterrupt` isn't caught at all.
  - Expected: write to a `.unrm-tmp-*` file in the same folder, fsync it, then `os.link`/`rename` it to the final name (link+unlink keeps the O_EXCL no-clobber guarantee). On any error, unlink the temp file. A file under its final name is then always complete.
  - Test idea: `test_write_failure_leaves_no_final_file`: monkeypatch `os.write` to write half and raise `OSError(ENOSPC)` (and in a second case `KeyboardInterrupt`). Assert the target doesn't exist and no `.unrm-tmp-*` is left behind. Then re-run and assert `create`.
  - Status (fix-plan item 1, 2026-12-15): fixed in 70ab5b4. Restore creates go through a temp file and a no-replace publish (link, or rename on Windows), so a full disk or Ctrl-C mid-write no longer leaves a partial file under the final name.

- [x] RT-28 [severity: high] Redirects and heredocs inside `( cd x; … )` or after `pushd x` are resolved against the outer cwd: a fabricated EXACT on the wrong file, and the real target stays EXACT
  - Repro (`b_pushd.py`): Write `/proj/a.txt`=`keep`, `/proj/sub/a.txt`=`orig` (and the same for `b`). Then Bash `pushd sub && cat > a.txt <<'EOF'\nnew\nEOF` and `(cd sub; cat > b.txt <<'EOF'\nnew-b\nEOF\n)`. Run `restore /proj --to out`.
  - Observed: `/proj/a.txt` and `/proj/b.txt` come back as `new` / `new-b` (best `exact`, source `Bash heredoc`), and `/proj/sub/a.txt` / `sub/b.txt` as `orig` / `orig-b` (exact, not stale). **All four are wrong.** Cause: in `bash._command`, redirects are handled before the `if not ok` (subshell) check, using a cwd that wasn't updated: a `cd` inside a subshell keeps the outer cwd, and `pushd`/`popd` aren't treated as `cd` at all. Related: `(cd sub && echo x > a.txt)` taints `/proj/a.txt` (soft) and leaves `/proj/sub/a.txt` exact, and `env -C sub sh -c '…'` does the same.
  - Expected: after a `cd` the parser can't follow (inside a subshell, `pushd`, `cd $VAR`), the cwd becomes unknown (None). Relative redirect or heredoc targets are then unparsed, never a FULL event. Treat `pushd DIR` like `cd DIR`, and `popd` as an unknown cwd.
  - Test idea: `test_subshell_cd_heredoc_not_exact` and `test_pushd_heredoc_resolves_or_unknowns`: neither `/proj/a.txt` nor `/proj/b.txt` may gain a Bash heredoc version, and `/proj/sub/*.txt` must be stale/unknown.
  - Status (fix-plan item 7, 2026-12-15): fixed in 7275800. cd, pushd, popd and ( ) subshells inside one Bash command are followed; a cwd move the parser can't follow ($VAR, $(...), -, ~user) leaves the cwd unknown instead of guessing. `env -C dir cmd` is still not followed (fix-plan Follow-ups).

- [x] RT-29 [severity: high] The RT-09 clock-skew check is keyed by `session_id`, but subagent transcripts share their parent's `sessionId`, so skew between subagents (or a subagent and the main thread) is never caught
  - Repro (`b_sidechain.py` vs `b_sidechain_ctrl.py`): main writes `f.txt`=`old`. Subagent A writes `from-A`. Subagent B then writes `from-B`, and its `originalFile` is `from-A`. A's records carry a timestamp 10 s later than B's (its result was logged late). The control is the same data as two separate main sessions.
  - Observed: the control gives the SKEW `unknown` version and best = `originalFile` `from-B`, which is correct. The subagent version gives best `exact` / `Write` = **`from-A`**, and restore writes `from-A`. Cause: `replay.run` checks `log.bases.get(text, {sid}) - {sid}`, and both sidechains have the same `sid`.
  - Expected: key the bases by transcript (or `(session_id, agentId)`/`Origin.transcript`), not by session id, so parallel/background subagents and the main thread count as separate writers.
  - Test idea: `test_skew_between_subagents_detected`: the scenario above through `fixturegen` `subagent()`. Assert that the last version is `unknown` with the SKEW note and that best's sha is `from-B`.
  - Status (fix-plan item 8, 2026-12-15): fixed in 1d8f3a6. The RT-09 bases are keyed by the transcript (Origin.transcript), not the session id, so skew between subagents, or between a subagent and the main thread, is caught.

- [x] RT-30 [severity: medium, verified] CRLF and UTF-16 files are probably rebuilt as LF/UTF-8 yet labelled exact
  - Reasoning (not reproduced against real Claude Code; the binary's JS couldn't be inspected): Claude Code's Edit/Read/Write tools are believed to read a file with CRLF→LF normalization and BOM-based UTF-16LE detection, log the normalized text (`originalFile`, `file.content`, `oldString`), and write back with the file's original line endings and encoding. unrm encodes every logged string as UTF-8 bytes as-is (design §2.3 "Byte rules"). For a CRLF or UTF-16 file that Claude only Read or Edited, the rebuild would then be the LF/UTF-8 text labelled `exact`. log-format.md §9 found zero CRLF in 646 Writes on one macOS machine, which fits normalization just as well as it fits "no CRLF files".
  - Expected: verify once, by having Claude Code edit a CRLF file and a UTF-16LE-BOM file in a scratch folder and comparing `unrm verify`. If confirmed: when a file-history blob or the disk shows CRLF/UTF-16, or the logged text came from Read/originalFile alone, downgrade to a `warnings` entry ("line endings/encoding may differ") or convert using the blob's style.
  - Test idea: a fixture with a file-history blob containing `a\r\nb\r\n` followed by an Edit whose originalFile is `a\nb\n`. Assert that best carries a line-ending warning instead of a plain exact.
  - Status (fix-plan item 10, 2026-12-15): the U+FFFD part is fixed: a Read whose text contains U+FFFD (how Claude Code shows a file that is not UTF-8) is now `unknown` with a note, not exact. The CRLF and UTF-16 part is still open and needs the one-time check above with a real Claude Code run (not done here).
  - Verified 2026-12-16 with a real Claude Code run (Read + Edit on CRLF, UTF-16LE-BOM, latin-1 and LF scratch files): Claude Code logs CRLF as LF everywhere (Read content, originalFile), so no log signal exists; Read hides the BOM, originalFile keeps a leading U+FEFF. Fixed as far as the logs allow (1c107ec): text starting with U+FEFF is lossy (Edit/MultiEdit unknown, earlier reads in the transcript downgraded), `verify` says "line endings only" for CRLF-only mismatches, and README "Honest limits" states that CRLF files rebuild as LF and a read-only UTF-16 file rebuilds as UTF-8.

- [x] RT-31 [severity: medium] Quadratic regexes: one long dot-less token in a Bash command stalls every scan (100 KB → 27 s; 1 MB → ~45 min)
  - Repro (`redos.py`, `b_redos.py`): Bash `python3 gen.py <<'EOF'\n<100,000 hex chars>\nEOF`, then `unrm list`. The same happens for a long word argument of any unknown command (`foo aaaa…`) and for a long digit run.
  - Observed: `bash.parse` takes 0.07 s / 0.27 s / 1.09 s at 5k/10k/20k chars, and `unrm list` takes 6.9 s at 50 KB and 27.5 s at 100 KB. That is O(n²): `_FRAGMENT = [\w.~+@%-]*[./][\w./~+@%-]*` backtracks over the whole run from every start position when there is no `.` or `/`. `_FRAGMENT.findall(body)` scans the whole heredoc body before the `[:_MAX_FRAGMENTS]` cut. `records._HINT_PATH` has the same shape (0.43 s at 20k). Hex, long base-10 data or a minified blob in a heredoc are realistic, and the cost is paid on every command and every TUI start.
  - Expected: linear time. For example, match `[\w.~+@%-]+` runs and keep those containing `.` or `/`, or cap the scanned length (only the first N KB of a body).
  - Test idea: `test_bash_parse_linear_on_long_tokens`: `parse("foo " + "a"*200_000)` and a heredoc body of 200k hex chars each finish in < 0.5 s.
  - Status (fix-plan item 5, 2026-12-15): fixed in dd4ba23. `_FRAGMENT` is now a run regex plus a filter and `_HINT_PATH` is anchored, so both are linear; a 1 MB token scans in about 0.1 s.

- [x] RT-32 [severity: medium] Memory grows with edits × file size: 10 MB of logs → 1.27 GB RSS
  - Status (fix-plan item 12, 2026-12-15): fixed. Each draft is hashed and sized when recorded, and only the current state and the newest confirmed exact/partial draft keep their text. content() re-materializes other versions with a forward replay, using the same rules as the scan (this also fixes a version shift after RT-09 skew drafts), and returns nothing if the bytes don't match the recorded sha256. 2 MB × 300 Edits: tracemalloc peak 38 MB for the scan (was 1,254 MB), 16 MB for content() (was 636 MB).
  - Repro (`b_amp.py`): Write a 2 MB file, then 300 one-line Edits with `originalFile: null` (63% of real Edit results per log-format.md §5). The log is 10 MB. Run `/usr/bin/time -l unrm list`.
  - Observed: 1,269,972,992 bytes maximum RSS. `PathLog.drafts` keeps a full `("E", text)` for every version, and `core._record` then encodes and sha256-hashes every one of them (`datas = [_state_bytes(d.state) …]`). A 5 MB generated file (lockfile, JSON fixture) edited 2,000 times would need ~10 GB.
  - Expected: keep the full text only for the current state and for `best`. Store size/sha for the rest, and re-materialize on demand (`content()` already replays).
  - Test idea: a `tracemalloc` bound in a test: a 1 MB file plus 200 edits stays under ~50 MB peak.

- [x] RT-33 [severity: medium] A non-UTF-8 stdout crashes with a Rich traceback, and `restore` crashes **after** writing: exit 1 and empty `--json`
  - Repro (`b_uni.py`, a path `/proj/café/日本.txt`): `PYTHONIOENCODING=ascii unrm … list` (also `cp1252`, `latin-1`, or `PYTHONUTF8=0 LC_ALL=C`). On Windows with Python 3.10–3.14, any redirected output (`unrm list --json > f.json`) uses the ANSI code page by default.
  - Observed: `UnicodeEncodeError` traceback, exit 1. `restore … --to out --json` with cp1252 writes both files and then crashes. stdout is 0 bytes and the exit code is 1, which the docs define as "nothing matched or nothing written". A script that retries on non-zero restores twice. `LANG=C` / `LC_ALL=POSIX` alone are fine (PEP 538 coercion), as are `TERM=dumb` and `NO_COLOR`.
  - Expected: reconfigure stdout/stderr with `errors="backslashreplace"` (or force UTF-8 for `--json`) at startup, so output can never fail after a write.
  - Test idea: `test_restore_json_ascii_stdout`: run the CLI in a subprocess with `PYTHONIOENCODING=ascii` on a non-ASCII path. Assert valid JSON on stdout and exit 0.
  - Status (fix-plan item 4, 2026-12-15): fixed in afaab29. `main()` reconfigures stdout and stderr with `errors=backslashreplace`, and `--json` falls back to all-ASCII JSON when the stream can't encode it.

- [x] RT-34 [severity: low] A failed overwrite leaves debris, and `--force` can never succeed on filesystems without hard links
  - Repro: `--in-place --force` (pty, answer `a`) on a full 1 MB image: data is safe, but three 0-byte `.unrm-tmp-*` files and three `.unrm-bak-*` links are left behind (`_write_new` for the temp file raises before the `try` that unlinks it). On exFAT: `error: OSError: Operation not supported` from `os.link`, and the file is unchanged.
  - Expected: unlink the temp file on every failure path, and remove the just-made `.unrm-bak` link if the replace didn't happen. On EPERM/ENOTSUP from `link`, fall back to a copied backup (O_EXCL) or say plainly "this filesystem has no hard links; restore to a folder instead".
  - Test idea: monkeypatch `_write_all` to raise ENOSPC during an overwrite. Assert the directory listing is exactly what it was before (no `.unrm-tmp-*`, no new `.unrm-bak-*`).
  - fixed on fix/bugs-8-22 (find it with `git log --grep RT-34`): EPERM, ENOTSUP or EXDEV from the backup link now give "can't keep a backup (...): this filesystem has no hard links (e.g. exFAT/FAT); restore with --to <folder on another disk> instead", tested by `test_overwrite_without_hardlinks_says_why`; the file and folder stay untouched. The leftover `.unrm-tmp-*` debris was already fixed by RT-27 (70ab5b4). The leftover is now fixed (261216-o5a): an overwrite that fails before the replace removes its just-made `.unrm-bak-*`, but only while the backup, the target and the pre-link stat are still the same device and inode (a second name for the untouched original). The backup is opened first and the fd held across the unlink; if the target was replaced meanwhile, the old bytes are written back under the backup name from that fd, and any stat error keeps the backup (`test_failed_overwrite_drops_twin_backup`, `test_failed_overwrite_race_keeps_old_bytes`). No copied-backup fallback was added.

- [x] RT-35 [severity: low] Two default restores started in the same second: the second fails everything instead of taking `-2`
  - Repro: two `unrm restore /proj --json` started in parallel from the same cwd (3 of 3 trials).
  - Observed: one gets exit 0. The other gets exit 3 with every item `error: output folder: File exists`. The planner picks the free name, but `_open_root_unchecked` doesn't retry when its `mkdir` loses the race. Safe, but surprising.
  - Expected: on `FileExistsError` for a fresh root, try the next `-N` name.
  - Test idea: pre-create the planned fresh root between `plan_restore` and `apply_plan`. Assert that the items land in `<ts>-2`.
  - Status (fix-plan item 3, 2026-12-15): fixed in 995eeb0 and 5e7b7f2. A fresh root whose mkdir loses the race moves on to `<ts>-2..-99`, and fresh plans never record a root id, so five same-second default restores each land in their own folder.

- [x] RT-36 [severity: low] TUI: `q` during a scan closes the UI, but the process keeps running until the current transcript is done
  - Repro (`pilot.py quit_during_scan` on the RT-31 100 KB tree): `q` is handled in 0.1 s, and the process exits after 28 s. Cancellation is only checked in the per-transcript progress callback.
  - Expected: also check `worker.is_cancelled` every N lines inside `scan_file` (via the progress hook), or run the scan in a daemon thread so exit isn't blocked.
  - Test idea: Pilot test with a fake `api.scan` that sleeps in a loop calling `progress`. Quitting returns in < 1 s.
  - Status (fix-plan item 13, 2026-12-15): fixed in 6cde00b. The engine calls the progress callback once per decoded record, so the TUI's cancel check runs mid-transcript and q no longer waits for the current transcript to finish; follow-up in 0c60976 (q also cancels while file records are built).

- [ ] RT-37 [severity: low] CI never runs the Python the repo develops on, or the dependency floors
  - `.python-version` is 3.14 (the local venv is 3.14), but the CI matrix stops at 3.13. `pyproject` declares only lower bounds (`textual>=0.80`, `typer>=0.12`, `rich>=13`, `orjson>=3.9`), and `uv sync --locked` always tests the newest locked versions, so the floors are untested. Workflows themselves look fine: SHA-pinned actions, `persist-credentials: false`, `contents: read`, no `${{ github.* }}` in `run:`, and trusted publishing isolated in its own job with `id-token: write`.
  - Expected: add 3.14 to the matrix, and add one job with `uv sync --resolution lowest-direct` (or raise the floors to what is tested).

- [x] RT-38 [severity: low] Misleading plan output
  - A file sitting where a directory is needed (`out/proj/sub` is a file) gives `skip: unsafe path` with **target = the root** and reason "path is not safe to write", not the blocking component. A run from inside the claude dir prints "wrote 0 file(s) to …/unrm-restored/<ts>", naming a folder that was never created.
  - Expected: report the real target and say "a file is in the way at …". Say "nothing written (output folder is inside the claude dir)".
  - Status (fix-plan item 23, 2026-12-15): fixed. A regular file where a folder is needed now gives target = the would-be file and the reason "a file is in the way at <path>" (action and exit code unchanged; --in-place still says "not safe"). A restore that writes nothing prints "nothing written (<reason>)" when every item shares one reason, e.g. "nothing written (output folder is inside the claude dir)".

### Tried and held (round 4)

- **Filesystem**: read-only target subdir → per-item `PermissionError`, the rest written, exit 3. Unwritable cwd → `output folder: Permission denied` for each item. A path of 6×250-byte components (> PATH_MAX) is written correctly through the dir_fd walk. A newline in a name → `%0A`. exFAT restore folder: hostile characters were already escaped, and no clobbering happened. A forced overwrite on a full disk or on exFAT never lost the original (the hard-link backup failed first, or the replace never ran).
- **Concurrency**: two restores into the same `--to`, and `--in-place` racing a file creation: O_EXCL makes the loser report `File exists` with nothing overwritten. A growing or truncated last transcript line is counted as garbled. No partial JSON prefix can parse as a record.
- **Hostile environment**: `--claude-dir /` → "no files match" (exit 1). A FIFO → "claude dir not found" (exit 2), no hang. cwd inside the claude dir → every item `skip: target inside claude dir` and nothing created. `LANG=C`, `LC_ALL=POSIX`, `TERM=dumb`, `NO_COLOR` all work (see RT-33 for real non-UTF-8 encodings). HOME-unset was not run (it would read the real `~/.claude`).
- **ReDoS, other shapes**: unclosed quotes, 20k backslashes, 2k nested `$(`, 2k heredoc markers, quote-heavy words: all linear (< 10 ms). Only RT-31's shape is quadratic.
- **TUI (Pilot)**: names with OSC title, `ESC[2J`, OSC 52 clipboard, BEL, Rich markup `[bold]`/`[link=file://…]`, `:warning:`, U+202E. They never reach the screen raw (no ESC/BEL in the exported screen, no markup applied) in the file list, timeline, diff or restore modal. The restore lands only in `./unrm-restored/<ts>/`, with escaped names. The TUI calls `plan_restore` without `to`/`in_place`/`force` and `apply_plan(confirm=lambda _: False)`, so no path leads to an overwrite or a write outside the fresh root. A 2 MB diff renders in 0.01 s.
- **Output channels**: `--json` escapes C0/C1/bidi/zero-width/surrogates and stays valid JSON for hostile names. The `try: unrm list --glob '…'` hint is built from the user's own argument with `shlex.quote` and then display-escaped, so it can't inject.
- **Exactness**: quoted-heredoc parsing (two heredocs in one command, `<<-`, indented or CRLF terminator, `$(…)` inside a quoted body, `>>` appended after the heredoc) gives FULL only for the exact `cat > f <<'X'` form, and the later appends taint it. Unicode-normalization or CRLF mismatches in `old_string` give `old_string not found` → UNKNOWN, never a wrong exact (the RT-30 risk comes from upstream normalization, not from replay).
- **Supply chain**: no import-time side effects (`__init__` only sets `__version__`). `python -m unrm` just calls `main()`. The build backend is pinned to `uv_build>=0.13.8,<0.14`.

Not covered: Windows (locked-file `os.replace`, cp1252 console end-to-end), real Claude Code behaviour for RT-30, and SIGKILL in a real process (the mechanism was shown with a simulated interrupt and ENOSPC).
