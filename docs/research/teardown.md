# Teardown: claude-file-recovery and csift

Date: 2026-12-10. Sources are shallow clones in `/tmp/unrm-ref/`, `gh api`, and one read-only run of claude-file-recovery against the local `~/.claude`. csift was **not** run (it needs a Rust toolchain build, and its `send`/`deliver`/`ack` commands write a `csift-channel` dir next to session files). Every csift claim below comes from reading its code and docs. No real paths or transcript content appear here.

## 1. Summary table

| | claude-file-recovery (CFR) | csift |
|---|---|---|
| Repo | hjtenklooster/claude-file-recovery | wdhwg001/csift |
| Language / deps | Python 3.10+; textual, typer, rich, orjson, pyyaml | Rust 1.89+; clap, serde_json, memmap2, rayon, regex, jiff, image, sha2 and more |
| Size | ~3.3k lines of Python | ~23.6k lines of Rust in `src/` plus ~5.8k lines of CLI tests |
| Version / last commit | 0.2.0 / 2026-02-28 | 0.13.0 / 2026-10-04 |
| Stars / forks / open issues | 111 / 2 / 0 | 34 / 0 / 0 |
| License | MIT | MIT |
| Scope | file recovery only | 17 subcommands: search, list, recover, image, plan, status, wait, send... Recovery is one feature of many |
| Write tool | yes (input content, then `toolUseResult` create/update) | yes |
| Edit tool | yes, string replace; uses `originalFile` as the pre-edit base | yes, applied by `structuredPatch` line position, string replace as fallback; checks `originalFile` disagreement as a boundary |
| MultiEdit | no | yes |
| NotebookEdit | no | yes (in `files`) |
| Read (full / windowed) | yes; content taken from the `tool_result` text, gutter stripped only for the `→` format | yes; content from `toolUseResult.file` (raw, no gutter), with a fallback for subagent records that have no `toolUseResult` |
| `structuredPatch` | ignored | used |
| `file-history` snapshots | reads backup blobs and uses them as content | lists them (`--list-backups`) and uses version jumps as "external write" boundaries; code comments say it never merges checkpoint content, one doc says it can continue from a matching checkpoint |
| Subagent transcripts | yes (walks `subagents/`) | yes, on by default, with parent/child topology |
| Bash writes | no | quoted heredoc, `echo`/`printf`, `truncate -s 0`, `>>` append, when the shape is unambiguous |
| Bash reads | no | `cat`, `head -n`, `sed -n 'A,Bp'` |
| Bash rm / mv / sed -i | no | parsed lexically, cwd-resolved, reported as heuristic "boundaries" (no content replay) |
| Event order | sorted by `(timestamp string, session id, line number)` across all files | transcript line order within a session, timestamps across sessions; abandoned (rewound) branches still replayed, labelled |
| Errored tool calls | detected, skipped in replay | detected; "modified since read" etc. become hard boundaries |
| Partial files | written out with blank lines padding the unknown parts | restore fails loudly; `--salvage` shows gaps explicitly |
| Output path safety | `out_dir / path.lstrip("/")`, no `..` check, silent overwrite | batch: `out_dir.join(path.trim_start_matches('/'))`, no `..` check, skips existing files unless `--force`; single `--out`: plain overwrite, no backup |
| Restore to original location | no (only into an output tree) | yes via `--out /abs/original` (overwrites) |
| Global "everything recoverable" list | yes (`list-files`, CSV) | `files` lists changed files; `recover` needs `--file` or a manifest |
| UX | TUI (Textual, fuzzy search, diffs, point-in-time) + CLI | CLI only, terse output aimed at agents; ships a Claude Code skill |
| Tests | none in repo (CI runs ruff lint + build) | ~3.2k `#[test]` functions, coverage and mutation-score badges |

## 2. What works

**CFR**
- Ran cleanly on today's logs: exit 0, no crash, no traceback.
- Fast: `list-files --csv` took 2.93 s wall, `extract-files` 1.72 s wall (450 JSONL files, 102,136 lines).
- Found **812** distinct files, exactly matching my own count of distinct `file_path` values in Write/Edit/Read `tool_use` inputs (812).
- Edit replay uses `toolUseResult.originalFile` as the base, so most Edits land on the right text even after a partial Read.
- Reads subagent transcripts and `file-history` backup blobs.
- Nice TUI: fuzzy, glob and regex search; diff view; point-in-time `--before`.
- Read-only on `~/.claude`: every write goes through `--output` (or the symlink YAML path). I confirmed this by grepping for `write_text`, `mkdir` and `open(...w` before running it.

**csift**
- By far the deepest model of the log format. It handles `structuredPatch`, `originalFile` disagreement, `staleReadFileStateHint`, `edited_text_file` attachments, blanked Read echoes, subagent records with no `toolUseResult`, and compaction and rewind branches.
- Refuses to fabricate: a partial file is an error unless you ask for `--salvage`, and gaps stay gaps.
- Replays an unambiguous subset of Bash writes and reads as content.
- Batch mode (`--files-from` + `--out-dir`) writes a `recovery-report.tsv` and skips existing files by default.
- Heavily tested, with a claims ledger (`INTROSPECTION.json`) pinned to a Claude Code version.

## 3. What breaks on today's logs (CFR, measured)

Census of `~/.claude/projects`, made with my own read-only script (`json` per line, counts only):

| metric | count |
|---|---|
| JSONL files (of which in `subagents/`) | 450 (326) |
| `tool_use` Write / Edit / Read / MultiEdit | 646 / 681 / 1,538 / 0 |
| `tool_use` Bash | 8,439 |
| `toolUseResult` with `structuredPatch` / `originalFile` | 667 / 667 |
| Read `tool_result` strings with a **tab** gutter (`^\s*\d+\t`) | 1,049 |
| Read `tool_result` strings with a `→` gutter | 0 |
| Read results that are image blocks | 448 |
| Read results with no `toolUseResult` (441 of them in subagent files) | 472 |
| `file-history-snapshot` / `file-history-delta` lines | 961 / 231 |
| Bash commands matching `rm` / `sed -i` / `mv` / `cat > X <<` | 351 / 428 / 25 / 632 |
| Tool-touched paths that no longer exist on disk | 179 of 813 |

**Bug 1: line-number gutter leaks into recovered files (high severity).** CFR strips Read line numbers only when the text contains `→` (U+2192). Today's Claude Code writes `     1\t...` (tab) instead: 1,049 tab-gutter results, zero arrow ones. CFR keeps the gutter. Measured with CFR's own scanner and reconstructor: **394 of the 675 files it produced are mostly gutter lines**, 389 of them because the final op was a Read. On disk, **389 of the 675 extracted files start with `     1<TAB>`**. They are not valid source files.

**Bug 2: 137 of 812 files produce no content** ("137 skipped (no content)"). Of these, 134 have only Read ops whose content CFR never captured; 282 Read ops in those files, 2 of them errors. Image Reads (448 results are image blocks) explain at least part of this. CFR reads only string `tool_result` content. 3 more files had every op filtered out as a no-op Edit.

**Bug 3: Bash-only files are invisible.** 96 distinct absolute paths were written by `cat > PATH <<` heredocs, and **69 of them never appear in any Write/Edit/Read**. CFR does not list them at all. (csift claims it replays quoted heredocs.)

**Bug 4: No deletion awareness.** CFR has no idea that a file was `rm`'d, moved or `sed -i`'d. It reports the last Write/Edit/Read state as current. Caveat on scale: my lexical pass found only 32 absolute `rm` operands and none matched a tool path, because most `rm`/`mv` commands use cwd-relative paths. Measuring this properly needs cwd resolution, which unrm must do anyway.

**Shapes CFR ignores entirely:** `structuredPatch`, MultiEdit (0 in today's logs, so this matters only for older logs), NotebookEdit, image Reads, `toolUseResult.file.content`, any Bash.

**Path traversal (both tools, latent):** both build the output path by stripping leading `/` and joining it under the output dir, with no `..` normalisation. Today's logs have **0** paths with a `..` segment and **0** relative paths, so it could not fire here. That is why running `extract-files` was safe. A crafted or odd log line could still write outside the output dir in CFR. In csift the batch targets come from a user-supplied manifest, so the risk there is lower. Both follow symlinks and overwrite: CFR always, csift with single `--out` or batch `--force`.

## 4. License notes

- Both are **MIT** (`LICENSE` in each repo; `gh api` reports `MIT` for both). Copying code would be allowed with attribution, but the house rule is ideas only, so we copy nothing.
- Log-format facts (field names such as `toolUseResult.file.startLine`, `structuredPatch`, `file-history/<session>/<hash>@vN`) are facts about Claude Code, not their expression. We should still verify each one against our own logs and fixtures rather than cite their docs.
- csift's README says it will not publish its transcript corpus or reverse-engineering method. We must not reuse its `INTROSPECTION.json` claims as our evidence.

## 5. Ideas to beat both (ranked)

1. **Correct Read content, always.** Take text from `toolUseResult.file.content` when it is present. Otherwise strip either gutter (tab or `→`) by line-number pattern. Ship a fixture test for each format. This alone beats CFR on 389+ files today.
2. **Deleted-file timeline as the headline.** Resolve Bash `rm`/`mv`/`sed -i`/`git checkout|restore|reset` operands against each record's `cwd` and show "written here, deleted there by `rm`, recoverable state = X". Follow `mv` renames as path aliases. csift only flags these as boundaries and CFR ignores them. This is unrm's reason to exist.
3. **Bash heredoc / `echo >` / `tee` writes as content** (69 such files are invisible to CFR today). Admit only unambiguous shapes, as csift does, and label each recovered file with the source it came from.
4. **Safe restore by default.** Normalise and reject `..`, never follow symlinks out of the target root, never overwrite without a `.unrm-bak`, and offer a dry run that shows the diff against disk. Neither rival does all of this. It is an easy, verifiable README claim.
5. **Honest completeness per file:** `complete` / `partial (lines a-b unknown)` / `stale (modified after last seen)`. Don't pad gaps with blank lines (CFR) and don't just refuse (csift's default). Show it in the TUI list.
6. **Use `file-history` blobs as a verified content source.** Path key is the first 16 hex chars of sha256(abs path), plus `@vN`. Accept a blob only when it agrees with a transcript anchor, or label it "checkpoint-only". csift deliberately mostly refuses this, and CFR trusts it blindly.
7. **Use `structuredPatch` plus an `originalFile` cross-check** to detect drift between our replay and reality, and flag it.
8. **One-command UX for humans:** `unrm` opens a TUI listing deleted files first. csift has no TUI and is aimed at agents. CFR's TUI shows everything with no deleted/alive distinction.
9. **Image Reads:** list them as "binary, seen as image", so they don't silently vanish as in CFR's 134 empty files.
10. **Tests from synthetic fixtures** covering every shape above. CFR has none, and a test suite is a credible differentiator against it, though not against csift.

## 6. Facts safe to claim in a README comparison

Each fact is as of 2026-12-10 and comes with how it was verified.

| claim | verified by |
|---|---|
| claude-file-recovery 0.2.0 leaves Read line-number prefixes (`N<TAB>`) in recovered files for current Claude Code logs | code: `strip_read_line_numbers` matches only `\d+→`; run: 389 of 675 extracted files begin with `     1<TAB>` |
| CFR strips only the `→` gutter, and current logs use tab gutters | own census: 1,049 tab-gutter vs 0 arrow-gutter Read results |
| CFR does not parse Bash commands, so files written only via shell heredoc are not listed | code: scanner handles only `Write`/`Edit`/`Read` names; census: 69 heredoc-only paths |
| CFR does not handle MultiEdit, NotebookEdit or `structuredPatch` | code: `scanner.py` tool-name branches; `structuredPatch` is mentioned only in a docstring |
| CFR does not track rm/mv deletions | code: no Bash handling anywhere in `core/` |
| CFR has no test suite in its repo | `find` for test files returned none; CI runs ruff + build only |
| CFR and csift batch mode do not reject `..` in output paths | code: `cli.py` `rf.path.lstrip("/")`; csift `recover/run.rs` `out_dir.join(target.trim_start_matches('/'))` |
| csift has no TUI | README subcommand table, Cargo deps (no TUI crate) |
| csift does not replay `rm`/`mv`/`sed -i`; it reports them as heuristic boundaries | SPEC.md §6.7 extraction table; `skills/csift/references/disk.md` |
| csift single-file `--out` overwrites without a backup | code: `render.rs` `write_out_guarded` calls `std::fs::write` directly |
| Both tools are MIT-licensed | `LICENSE` files + `gh api repos/...` |

Avoid claiming that unrm is faster than csift (csift was not benchmarked here) or that csift mishandles any specific shape (it was not run).

## Reproduction

- Clones: `/tmp/unrm-ref/claude-file-recovery` (commit 80e38f1), `/tmp/unrm-ref/csift` (commit 35c9fae).
- CFR venv: `/tmp/unrm-ref/venv`. Outputs: `/tmp/unrm-ref/out/list.csv` and `/tmp/unrm-ref/out/extract/`. These contain real content, so keep them out of the repo and delete them when done.
- My census scripts lived in the session scratchpad. They print counts only.
