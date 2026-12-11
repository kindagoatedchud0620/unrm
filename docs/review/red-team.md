# Red-team review

All data is synthetic. Hostile trees were built under `/tmp/unrm-redteam/` with `tests/fixturegen.py` or hand-written JSONL. Every run used `--claude-dir /tmp/unrm-redteam/<case>/.claude`. Builder scripts are in `/tmp/unrm-redteam/scripts/` (`build.py`, `safety.sh`, `race.py`, `robust.py`, `split.py`).

Counts: **critical 0, high 2, medium 8, low 7.**

No finding writes outside the output root or into the claude dir. The worst problems are wrong "exact" labels and crashes.

## Findings

- [ ] RT-01 [severity: high] `mv`/`cp` from an untracked source onto a tracked file leaves the target EXACT with its old content
  - Repro: `s.write("a.txt","v1\n"); s.bash("cp /some/untracked/file a.txt")`. The same happens with `mv /tmp/elsewhere b.txt` and with the common atomic-write pattern `echo x > o14.txt.tmp && mv -f o14.txt.tmp o14.txt` (case `stale_exact`, `exactness`). Run `unrm --claude-dir … list --json`.
  - Observed: the target shows `best: exact`, `best_source: Write`, and only 1 version. No event is recorded for the cp/mv at all. Cause: `replay.run` only expands mv/cp over sources that are already in `logs` (`moves = [g for g in logs if g == sk …]`), so an untracked source does nothing to the destination.
  - Expected: the destination (or `dst/basename` when `into`) becomes UNKNOWN ("overwritten by Bash mv/cp from an untracked file"), and `best` falls back with a warning.
  - Test idea: `test_mv_untracked_source_over_tracked_marks_unknown`: Write f, then Bash `mv tmp f`. Assert that the last version of f has quality `unknown` and source `Bash mv`. Add the same test for `cp`.

- [ ] RT-02 [severity: high] git commands that rewrite the working tree leave files EXACT (`git reset --hard` is in the spec but not implemented)
  - Repro: Write `d.txt`, then Bash `git reset --hard HEAD~1`. Also tried `git stash`, `git checkout other-branch`, `git pull`.
  - Observed: 1 version, `best: exact`, no event. `_catch_all(rest[1:])` only looks at operands, and these commands have no file operands. Design §2.5 says "`git reset --hard` (UNTRACKED for every tracked file under the repo cwd)".
  - Expected: every tracked path under cwd (or under the `-C` dir) gets a soft UNTRACKED event for `reset --hard`, `stash` (push/pop/apply), `checkout <branch>`, `switch`, `pull`, `merge`, `rebase`, `cherry-pick` and `revert`.
  - Test idea: `test_git_reset_hard_untracks_repo_files`: Write `proj/x`, then Bash `git reset --hard`. Assert `rec.versions[-1].quality == UNKNOWN`. Parametrize over the subcommands above.

- [ ] RT-03 [severity: medium] Directory operands of unknown commands don't taint the tracked files under them
  - Repro: Write `src/e.py`, then `ruff format src/`. Also `rsync -a backup/ .`, `python fix.py` (the script rewrites f.txt).
  - Observed: `src/e.py` stays EXACT with 1 version. The soft "untracked" op on `src` only matches a log key equal to `src`. `.` is skipped entirely.
  - Expected: soft UNTRACKED for every tracked path under a directory operand, including `.` and the cwd. At minimum this should apply to known formatters (`ruff`, `black`, `prettier`, `gofmt -w`, `eslint --fix`, `rsync`, `make`, `npm run`).
  - Test idea: `test_unknown_command_dir_operand_taints_children`: Write `src/a.py`, then Bash `black src/`. Assert the last version is `unknown`.

- [ ] RT-04 [severity: medium] `mv f dir` into an untracked directory creates a fake EXACT file named `dir` (R7 says the destination should be UNKNOWN)
  - Repro: Write `o19.txt`, then `mv o19.txt dir` (case `exactness`).
  - Observed: a record `/…/dir` with `best: exact`, `source: Bash mv`. A restore writes a *file* `dir` holding o19's content, while the real file is `dir/o19.txt`.
  - Expected: per R7, when `into is None` and nothing tracked lies under `dst`, the destination is UNKNOWN (with no content), and the source gets `moved_to` set with a note that the target is ambiguous.
  - Test idea: `test_mv_ambiguous_dest_is_unknown`: assert that no FileRecord at `dst` has an EXACT best.

- [ ] RT-05 [severity: medium] Crash: a tool_result content block whose `text` is not a string kills every command
  - Repro: a Read tool_use plus a tool_result with `"content":[{"type":"text","text":5}, …]` (`robust_split/14`).
  - Observed: `TypeError: sequence item 0: expected str instance, int found` from `records._text_of`, with a full Rich traceback, in `list`, `show`, `restore` and `verify`. One bad record makes the whole tool unusable.
  - Expected: non-str `text` is ignored, and the record is counted in `unknown_shapes`.
  - Test idea: `test_text_block_non_string_does_not_crash`: assert that `scan()` returns and `stats.unknown_shapes` (or `skipped`) is greater than 0.

- [ ] RT-06 [severity: medium] Crash: a timestamp at the edge of the datetime range kills every command
  - Repro: `{"type":"user","timestamp":"0001-01-01T00:00:00+14:00","message":{"content":[{"type":"tool_result","tool_use_id":"zz2"}]}}`. `9999-12-31T23:59:59-14:00` triggers the same failure.
  - Observed: `OverflowError: date value out of range`. `records.parse_ts` only catches `ValueError` around `astimezone`.
  - Expected: the timestamp is treated as missing (None).
  - Test idea: `test_parse_ts_out_of_range_returns_none`: `assert parse_ts("0001-01-01T00:00:00+14:00") is None`.

- [ ] RT-07 [severity: medium] Terminal escape injection through log paths in table output
  - Repro: Write `"/x/\x1b[31mred\x1b[0m"` and `"/x/\u202egnp.exe"` (case `traversal`), then run `unrm … restore /x --to out3 --dry-run | cat -v`.
  - Observed: the raw ESC reaches stdout in the path column (`^[[31m`), and so does the RTL override. `rich.markup.escape` only escapes `[`, not control characters. An OSC sequence (`\x1b]52;c;…\x07` writes the clipboard on some terminals, and `\x1b]0;…` sets the window title) passes through the same way. The *written file names* are safe because `_escape` turns control characters into `%1B`.
  - Expected: display strings replace C0/C1 control characters and bidi overrides (U+202A–202E, U+2066–2069) with visible escapes in `list`, `missing`, `show`, `restore` and the TUI.
  - Test idea: `test_table_output_has_no_control_chars`: run `list` on a tree with an ESC in a path. Assert `"\x1b" not in stdout` and `"\u202e" not in stdout`.

- [ ] RT-08 [severity: medium] Multi-path Bash ops make replay quadratic
  - Repro: 100k Writes plus 2k Bash commands of the form `rm -rf /qK && mv /qK /rK && rm /p/*.x` (case `many`).
  - Observed: `unrm list` takes 57.5 s with 690 MB RSS (the target is ≤ 2 s). Every `rm_tree`, `rmglob` and `mv`/`cp` scans all of `logs` in `replay.run`.
  - Expected: a prefix index (a sorted list of keys or a dir trie) for `rm -r`/`mv`, and a literal-prefix prefilter for globs.
  - Test idea: `test_many_rm_ops_scale`: 20k paths and 2k `rm -rf /nonexistent` ops. Assert `scan` finishes in under 3 s.

- [ ] RT-09 [severity: medium] Cross-session ordering ignores `originalFile` evidence, so the wrong version is labeled exact
  - Repro (case `skew`): session A writes `f.txt` = `A-old`. Session B writes `B-new`, and its result carries `originalFile: "A-old"`, but B's clock is 1 h behind.
  - Observed: B is replayed first, then A, so `best = A-old`, EXACT, with no warning. B's `originalFile` proves that A came before B.
  - Expected: when a BASE (originalFile) equals the content of a *later-ordered* FULL event from another session, warn "timestamps disagree with content". At minimum, don't call the result exact without that warning.
  - Test idea: `test_cross_session_skew_detected_by_original_file`: assert that `best.warnings` is non-empty, or that best is `B-new`.

- [ ] RT-10 [severity: medium] A stale fallback is presented as a plain "exact"
  - Repro: Write `s.txt`, then `sed -i '' 's/a/b/' s.txt`. Also `python3 -c "open('p.txt','w')…"` and `cat > o11.txt <<'EOF' … EOF` followed by `sed -i … o11.txt` in the same command.
  - Observed: `list` shows `best: exact` and `restore` writes the older content. Nothing in the list row or the restore plan says that later changes are unknown. This follows the design ("best still falls back to the last true EXACT"), but it is the "wrong exact" failure the design calls the worst one.
  - Expected: when the last confirmed version is UNKNOWN, show `best: exact (stale)`, or add a note column ("changed after this by `sed -i …`") to `list`, `missing` and the restore plan, and include `stale: true` in the JSON.
  - Test idea: `test_list_marks_stale_exact`: Write, then `sed -i`. Assert that the JSON file entry has `"stale": true`, or that the plan item reason mentions the later command.

- [ ] RT-11 [severity: low] A duplicated uuid or tool_use id with different content is dropped silently
  - Repro (case `skew`): session D reuses session C's record uuids (or tool_use id) but writes `second`.
  - Observed: `g.txt` = `first`, EXACT. D's write only adds to `stats.duplicates`. The first file wins, ordered by transcript mtime.
  - Expected: if a duplicate uuid's line bytes differ from the first copy, count it separately (`conflicting_duplicates`) and add a warning to the affected path.
  - Test idea: `test_conflicting_duplicate_uuid_warns`.

- [ ] RT-12 [severity: low] A file-history blob that is a symlink is followed outside the claude dir
  - Repro (case `fhdot`): `.claude/file-history/s1/linkblob -> /tmp/unrm-redteam/fhdot/outside.txt`, plus a snapshot that references `linkblob`.
  - Observed: the restore writes the outside file's bytes as `/p/linked.txt` (EXACT). An attacker would need write access to the claude dir, but this copies arbitrary readable files (for example `~/.ssh/id_*`) into a restore folder.
  - Expected: open blobs with `O_NOFOLLOW` (or check `lstat`) and require their realpath to stay under `file-history/`.
  - Test idea: `test_symlinked_blob_ignored`: assert that the path has no versions from FILE_HISTORY and that `missing_backup` (or `skipped["unsafe_blob"]`) is 1 or more.

- [ ] RT-13 [severity: low] The `--to` root itself is followed if it is swapped for a symlink between plan and apply
  - Repro: `race.py` calls `plan_restore(to=out3)`, then runs `rmdir out3; ln -s victim out3`, then `apply_plan`.
  - Observed: `x3.txt` is created in `victim/`. When the root is swapped to point into the claude dir, the item is refused ("target left the root"), and components *below* the root are safe (`NotADirectoryError`). The root open in `_walk_dir_fd` doesn't use `O_NOFOLLOW` and isn't compared against plan time.
  - Expected: record `(st_dev, st_ino)` of the root at plan time (or right after `makedirs`) and compare it with `fstat` of the opened root fd before writing.
  - Test idea: `test_apply_refuses_swapped_root`.

- [ ] RT-14 [severity: low] `--in-place --force` overwrites existing files, which contradicts CLAUDE.md rule 4
  - Repro: `restore …/exists.txt --in-place --project … --force` with a TTY (driven through a pty) and the answer `y`.
  - Observed: the file is overwritten with a hard-linked `.unrm-bak-<ts>` and the mode is kept, so no data is lost. CLAUDE.md says "`--in-place` only writes files that are currently missing", while design §4.1.5 allows force. `--dry-run --force` without a TTY shows `overwrite`, but the real run exits 3.
  - Expected: decide on one rule and align the docs and the code.
  - Test idea: `test_in_place_never_overwrites` (if CLAUDE.md wins).

- [ ] RT-15 [severity: low] Case and NFC folding follows the host OS, not the filesystem the logs came from
  - Repro (case `unicode_coll`): Write `/proj/README` and then `/proj/readme`. Also `/proj/d` together with `/proj/D/x`.
  - Observed (darwin): one record `/proj/readme` that also contains README's history, and `d/inner` is restored under `D/`. That is right for a case-insensitive APFS volume, but wrong for logs of a case-sensitive volume or Linux paths.
  - Expected: fold only when realpath shows the two keys are the same file, or when the volume is known to be case-insensitive. Otherwise keep separate records and let `plan_restore` handle the collision with `.unrm-dupN` (that part works).
  - Test idea: `test_fold_respects_case_sensitive_volume` (needs a case-sensitive temp volume, or a monkeypatched `FOLD`).

- [ ] RT-16 [severity: low, needs verification] The Read fallback may call a line-truncated read FULL
  - Shape: an old-format subagent Read result without `toolUseResult`, where one line was longer than the Read tool's per-line cap and was cut short in the text output. `strip_read_prefixes` accepts it, and with fewer than 2000 lines, no offset and first line 1 it becomes FULL (EXACT) with the cut-short line.
  - Expected: if any line is at or near the cap length (or ends with a truncation marker), treat the read as RANGE or UNKNOWN. Check this against the real Read output format (shape only; don't copy content).
  - Test idea: `test_read_fallback_long_line_not_full`.

- [ ] RT-17 [severity: low] The prefilter depends on compact JSON with `"type"` first
  - Repro (case `fhdot`, first try): a file-history-snapshot written by `json.dumps` with default separators (`"type": "file-history-snapshot"`).
  - Observed: silently ignored. `list` shows 0 files with no garbled or unknown count.
  - Expected: real logs are compact, so this is fine in practice. Still, count lines that the prefilter skips but that contain `file-history` or `tool_use` somewhere, so a format change shows up in `doctor`.
  - Test idea: `test_noncompact_snapshot_counted_or_parsed`.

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
| RT-15 | — | **accepted (documented limit).** Case/NFC grouping follows the host OS. Logs copied from a case-sensitive Linux machine to macOS may merge two paths that differ only by case. This is rare, and `show` lists every spelling seen. Revisit if reported. |
