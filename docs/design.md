# unrm design (v1)

Status: approved at Gate 1 (2026-12-10); revised after Phase 4 reviews. **§10 is authoritative where it differs from §1–9**; superseded sentences are struck through below. Inputs: `docs/research/log-format.md` (format-scout), `docs/research/teardown.md` (rival-teardown). Frozen code contracts: `src/unrm/engine/api.py`, `src/unrm/cli/safety.py`.

## 1. Architecture

```
~/.claude (read-only)
   │
   ▼
discover ──► stream lines ──► prefilter ──► decode (orjson) ──► dedupe ──► pair tool_use↔tool_result
                                                                              │
                         file-history snapshots/deltas + backup blobs ────────┤
                                                                              ▼
                                                               FileEvents (per canonical path)
                                                                              │ sort (ts, transcript, line)
                                                                              ▼
                                                               replay ──► Versions ──► FileRecord
                                                                              │        + disk status
                                                                              ▼
                                                              Index ──► CLI (Typer/Rich) / TUI (Textual)
                                                                              │
                                                                     safety.plan_restore → apply_plan
```

Modules: `engine/discover.py`, `engine/records.py` (decode + normalize shapes), `engine/paths.py`, `engine/bash.py`, `engine/replay.py`, `engine/filehistory.py`, `engine/core.py` (glue implementing api.py). `cli/` (commands + `safety.py`), `tui/`.

### 1.1 Discovery
- Main transcripts: `projects/*/<session>.jsonl`.
- Subagents: `projects/*/<session>/subagents/**/agent-*.jsonl` (covers the documented `workflows/*/` layout even though this machine has none).
- Skip: `journal.jsonl`, `*.meta.json`, `*.prefix.json`, `custom-title.json`, `tool-results/`, `model-calls/`, `history.jsonl`, `sessions/`.
- File-history: `file-history/<session>/<hash16>@v<N>`.
- Never decode the project dir name (lossy). Use each record's own `cwd`.

### 1.2 Scan pass
- Open transcripts `rb`, iterate lines (no fixed max line length; lines reach 1.8 MB).
- **Prefilter** before decoding: drop lines whose first ~40 bytes contain `"type":"api-request` (blobs repeat the conversation). Decode only lines containing one of `b'"tool_use"'`, `b'toolUseResult'`, `b'"tool_result"'`, `b'file-history-'`. Everything else counts as "seen, not needed".
- Decode with orjson. A decoding failure increments `garbled` and continues (truncated last line is normal for live sessions).
- Use only `assistant` and `user` records for tool calls, plus `file-history-snapshot` / `file-history-delta`. Any other `type` is counted in `unknown_shapes` only when it carries file-looking keys; known non-file types are ignored silently.
- **Dedupe**: first by record `uuid`, then by `tool_use_id` for tool_use blocks and tool_result blocks. (6,066 uuids are copied into resumed/forked sessions; replaying them would double every edit.)
- Normalize tool names: `bash` → `Bash`. Accept `file_path` and the legacy `path`/`file_text`; legacy Write calls that errored are dropped by the error rule anyway.

### 1.3 Pairing and errors
- tool_use (assistant) ↔ tool_result (user) by `tool_use_id`. The tool name comes from the tool_use, never from `toolUseResult.type` (Edit has no type).
- A result is an error if `is_error is True`, **or** `toolUseResult` is a `str`, **or** content starts with `<tool_use_error>`. Errored calls produce no event.
- A tool_use with no result (session killed mid-call): Write/Edit become **unconfirmed**, replayed with the warning "no tool result; may not have been applied".
- Old subagent files (2.1.326, 2.1.331) have no `toolUseResult`. There the tool_use input is the source, and success is judged from the result text.

## 2. Event model and reconstruction

### 2.1 Events (internal)
`FileEvent(path, ts, order=(ts or inherited, transcript_idx, line, block_idx), kind, payload, origin)`. Kinds:

| kind | from | payload |
|---|---|---|
| FULL | Write input `content` / `toolUseResult.content` | bytes |
| FULL | Read where `startLine==1 and numLines==totalLines` and not `truncatedByTokenCap` | `toolUseResult.file.content` |
| BASE | `originalFile` (non-null) in Edit/Write result | bytes (state *before* this op) |
| FULL | file-history backup blob that exists on disk | bytes, ts = `backupTime` |
| ABSENT | snapshot/delta with `backupFileName: null` | "file did not exist before this message" |
| PATCH | Edit `old_string/new_string/replace_all`, MultiEdit `edits[]` | ops |
| HUNKS | `structuredPatch`, `bashEditDiff.files[].hunks` | unified hunks |
| NB | NotebookEdit `cell_id/new_source/edit_mode/cell_type` | cell op |
| RANGE | ranged Read | (start, lines) |
| RM / MV / CP | parsed Bash | target(s), dest |
| UNTRACKED | other parsed Bash writes (`sed -i`, `perl -pi`, `>`, `>>`, `tee`, `truncate`, `git checkout --`, `git restore`, `git clean`, `find -delete`) | command |
| FULL | Bash `cat > f <<'EOF'` with a quoted delimiter, no other redirection | heredoc body + "\n" |

Read fallback without `toolUseResult`: strip line-number prefixes with `^\s*\d+(\t|→)` from **every** line (both formats, padded or not). Strip trailing `<system-reminder>…</system-reminder>` blocks. If any line fails the prefix pattern, the read becomes RANGE-unknown, never FULL.

### 2.2 Ordering
Sort by `ts`. Records without a time (file-history-snapshot) take `snapshot.timestamp`, and deltas use their own `timestamp`. Anything still timeless inherits the previous timed record in the same transcript. Ties break on `(transcript index, line, block index)`. ~~Clock skew across sessions is accepted: within one session, file order wins over timestamps when they disagree by less than 2 s.~~ (superseded by R6)

### 2.3 Replay (per path)
The state machine has `state ∈ {ABSENT, EXACT(bytes), PARTIAL(lines map), UNKNOWN}`, starting at `UNKNOWN`. A Version is emitted after every event.

- FULL → EXACT(bytes).
- BASE before a PATCH/HUNKS → set state = EXACT(base) first. If current EXACT ≠ base, record the warning "changed outside Claude before this edit" (this is also how outside edits are detected).
- PATCH on EXACT: `old_string` must occur exactly once (or `replace_all`), else state = UNKNOWN with a note. PATCH on PARTIAL: apply only if `old_string` lies wholly inside known lines, else UNKNOWN. On UNKNOWN: stays UNKNOWN, except that `new_string` becomes a PARTIAL fragment with no line numbers, which we don't use for v1.
- HUNKS: if a PATCH for the same op already applied, use the hunks only to *check* the result (mismatch → warning). If they stand alone (bashEditDiff), apply them to EXACT with strict context matching, else UNKNOWN.
- RANGE on EXACT: cross-check, warning on mismatch. On PARTIAL/UNKNOWN/ABSENT: merge the known lines (with `totalLines`) into PARTIAL.
- RM → ABSENT with `removed_by`. MV → the source becomes ABSENT and the destination gets the source's state (rename followed). CP → the destination gets a copy.
- UNTRACKED → UNKNOWN, until the next FULL/BASE.
- ABSENT (file-history null backup) → ABSENT.
- Byte rules: content is treated as UTF-8 text `str` from JSON, encoded back as UTF-8. Line endings are exactly what is in the strings (CRLF is preserved because we never split/join except for Read prefix stripping, which keeps `\r`). The trailing newline is exactly as given. Binary: image Reads mark `binary=True` with no content.
- U+FFFD (item 18): Claude Code shows a file that is not valid UTF-8 with U+FFFD, so a lossy view is never exact: a Read showing it is UNKNOWN (LOSSY_READ), an Edit/MultiEdit whose original or old_string shows it is UNKNOWN (LOSSY_EDIT), and a Write's originalFile showing it is dropped (no BASE version). Text Claude Code itself wrote stays EXACT even when it contains U+FFFD (a Write's content, an Edit's new_string; restored as UTF-8 EF BF BD). Trade-off: an Edit of a valid UTF-8 file that really contains U+FFFD is UNKNOWN too, which is the safe direction.

`best` = the newest EXACT version, else the newest PARTIAL, ignoring ABSENT/UNKNOWN. A restore uses `best` (or `version_at(T)`), so a deleted file restores to its last known content.

### 2.4 Paths
Canonical key: an absolute path string.
- A relative tool path is joined with the record `cwd`. Bash operands use the `cwd` plus any `cd X &&` earlier in the same command.
- `os.path.normpath` (lexical) is applied, with no `realpath` on log data. There is one exception: macOS aliases `/private/var`→`/var`, `/private/tmp`→`/tmp`, `/private/etc`→`/etc` are merged lexically.
- Symlinks: if the path exists on disk now, `realpath` is used only to *merge* two keys that point at the same file (alias table). The display key stays the most recent one seen.
- Windows paths (`C:\x\y`, `\\?\C:\…`) are detected and kept as `C:/x/y` keys (`PureWindowsPath`). On POSIX they are always shown as MISSING.
- NUL bytes and invalid surrogates in a path → the record is skipped and counted.

### 2.5 Bash parser (`engine/bash.py`)
`shlex` in POSIX mode with `punctuation_chars`. Commands are split on `&& || ; |` and newlines. `cd DIR` is tracked within one command. Heredoc bodies are cut out before tokenizing. Recognized: `rm [-rRf]`, `mv [-f] src… dst`, `git mv`, `cp [-r]`, `sed -i[SUF]`, `perl -pi`, `>`/`>>`/`tee [-a]`, `truncate`, `git checkout [ref] -- p…`, `git restore p…`, `git clean`, `git reset --hard` (UNTRACKED for every tracked file under the repo cwd), `find … -delete`, `unlink`. `rm -r dir` removes every tracked path under `dir`. Globs in operands are matched with `fnmatch` against tracked paths under the cwd. Anything unparseable (subshells, `$(…)`, variables in operands) → no event, counted under `bash_unparsed`. Python/other inline scripts are not executed or interpreted. If a tracked path appears literally inside one, the next version carries the warning "may have been changed by an inline script at T".

### 2.6 file-history
Each snapshot `trackedFileBackups[key]` gives the path `join(realParentDir, basename(key))` (verified 5,197/5,197). The blob is `file-history/<session>/<backupFileName>`, where session = the transcript's session id. A missing blob is counted in doctor and produces no event. Blobs are FULL sources with ts = `backupTime`. A blob that contradicts an EXACT transcript state at the same moment gets a warning, and the transcript wins.

### 2.7 Disk status
`MISSING` if `not os.path.lexists(path)`. `MATCH` if best is EXACT and the disk bytes equal `best.content`, whatever came after best: a later unknown event makes best stale (`stale_by`), shown as `match (stale)` in the CLI, but the disk still proves those bytes. Otherwise `CHANGED`. So `list`'s match count = verify's exact matches + `stale_match`. Reading the disk is lazy (only for listed files) and capped at 50 MB per file.

## 3. Engine API
Frozen in `src/unrm/engine/api.py`: `scan(claude_dir, Filter) -> Index`, `version_at`, `unified_diff`, `verify`, `doctor`, plus the dataclasses `Version / FileRecord / Index / ScanStats / VerifyReport / DoctorReport` and the enums `Source / Quality / DiskStatus`. Builders may add private helpers. A signature change needs the lead's sign-off and a note in the PR.

## 4. CLI spec

Global: `--claude-dir PATH` (default `~/.claude`, env `UNRM_CLAUDE_DIR`), `--json`, `-v/--verbose` (repeatable; `-v` prints unknown-shape and skip counts), `--no-color`. Time arguments (`--since/--before/--at`) accept ISO-8601, `YYYY-MM-DD`, or relative `3h`/`2d`.

| command | output |
|---|---|
| `unrm` | TUI (falls back to `list` if stdout isn't a TTY) |
| `unrm list [--missing] [--glob P] [--project PATH] [--since T] [--before T] [--json]` | path, status, best (exact/partial/—), last touched, session (short id) |
| `unrm missing` / `deleted` | missing files + "removed by `rm -rf src/` in session ab12 at T" when logged |
| `unrm show PATH [--at T] [--diff/--no-diff]` | timeline: ts, source, quality, session, note; diffs between consecutive EXACT versions |
| `unrm restore PATH\|GLOB… [--at T] [--to DIR] [--in-place] [--dry-run] [--force] [--yes-partial]` | plan table, then writes |
| `unrm verify [--json]` | exact-match %, checked/skipped counts, redacted mismatch reasons |
| `unrm doctor [--json]` | paths, versions, sessions, oldest, retention, warnings |

Exit codes: 0 ok, 1 nothing matched or nothing written (including exists-only plans), 2 usage, 3 refused (safety: unsafe path, claude dir, `--force` without a TTY, write error), 4 partial results only.

### 4.1 Restore safety rules (`cli/safety.py`)
1. Default root is `./unrm-restored/<YYYYmmdd-HHMMSS>/`, created fresh (it fails if it exists). Target = `root / <canonical path without anchor>`. A Windows `C:/x` maps to `root/C/x`.
2. `safe_target`: reject NUL, empty, or a component of `..` after lexical normalization. Then compute the target and require `commonpath([realpath(root), realpath(parent_of_target_existing_prefix)]) == realpath(root)`. Every directory component we create is created with `mkdir` (not `makedirs` over symlinks). If any existing component inside the root is a symlink, refuse.
3. Files are written with `os.open(O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW)` and the bytes are fsynced. A file is never opened for truncation unless the OVERWRITE path has been confirmed.
4. `--in-place`: the target is the original path. CREATE only if `not lexists(target)`, else SKIP_EXISTS. ~~The allowed root is `--project` if given, else `$HOME`; anything outside is SKIP_UNSAFE unless `--in-place-root DIR` widens it.~~ `--in-place` requires `--project`; only targets under it are allowed (R9).
5. OVERWRITE (in a restore folder or `--in-place`) needs `--force` **and** an interactive y/N per file (or one "all"). If stdin isn't a TTY, `--force` alone refuses (exit 3). Before an overwrite, the old file is hard-linked to `<name>.unrm-bak-<ts>` and then atomically replaced, keeping its mode (no data loss). This is the one documented way `--in-place` touches an existing file (RT-14, accepted).
6. PARTIAL versions are always written with a `.unrm-partial` suffix, with unknown ranges replaced by a marker line `⟪unrm: lines A–B unknown⟫`. They are never written in place (SKIP_PARTIAL_IN_PLACE).
7. `--dry-run` prints the full plan, writes nothing, and doesn't create the root.
8. The engine never writes. Only `apply_plan` does.

## 5. TUI
Textual app: a left pane with fuzzy search (path substring + subsequence scoring) and filters (missing / changed / all), plus a status column. The right pane shows the selected file's timeline table. Enter shows the diff of the selected version against the previous one. Space multi-selects, `r` restores the selection through `plan_restore` (dry-run preview → confirm → `apply_plan`, default root only), and `q` quits. Scanning happens in a worker with a progress bar.

## 6. Test plan
- **Fixtures** (`tests/fixturegen.py`): a builder API emits synthetic `~/.claude` trees. Each tree ships `expected.json`: `{path: {"best_quality", "best_sha256", "disk", "removed_by_kind"}}`. A table-driven test runs `scan` against every tree.
- Coverage list: Write create/update, Edit with or without originalFile, replace_all, a failed Edit (old_string missing), MultiEdit, NotebookEdit, full Read, ranged Read, image Read, Read fallback without toolUseResult (tab and → formats, padded/unpadded), injected `<system-reminder>`, errors (is_error / string toolUseResult / `<tool_use_error>`), legacy `path` Write, lowercase `bash`, subagent dirs (both layouts), file-history snapshot + delta + missing blob + null backup, Bash rm/rm -r/mv/cp/sed -i/>/heredoc/git checkout/cd chains, relative paths with cwd, `/private/tmp` aliases, a symlinked dir, a Windows path, a missing timestamp, resumed-session duplicate uuids, api-request-blob duplicates, a huge file (5 MB), unicode, CRLF, no trailing newline, a truncated last line, garbled lines, unknown record types.
- **Property tests (hypothesis)**: `safe_target` never returns a path outside the root for arbitrary strings (with `..`, NUL, unicode, Windows forms). The Read prefix stripper round-trips `render(strip(x)) == x`. Edit replay agrees with `str.replace` semantics.
- **CLI tests**: Typer `CliRunner` against fixtures, including `--json` schemas, dry-run creating nothing, `--in-place` refusing existing files, and `--force` without a TTY refusing.
- **Read-only guarantee test**: a scan of a fixture tree leaves the tree's mtimes and byte hashes unchanged, and `os.open`/`open` in write mode is never called under the claude dir (monkeypatched guard).
- **TUI**: Textual Pilot smoke tests (search, select, preview restore).
- CI: pytest + ruff + mypy on macOS/Linux/Windows × 3.10–3.13.

## 7. Speed plan
Baseline (format-scout, 724 MB / 450 files / 102k lines, warm): read-all 0.21 s, orjson-decode-all 0.90 s. claude-file-recovery `list-files`: 2.93 s.
**Target: `unrm list` (full scan + replay + disk stat) ~~≤ 1.5 s~~ ≤ 2.0 s warm on this machine** (§10). Measured with `unrm doctor -v` timing and a `scripts/bench.py` run 5×, median reported.
Levers, in order: the prefilter (skips blobs, ~70% of lines undecoded), lazy disk reads, no regex on hot lines. If needed, a process pool per transcript. A persistent cache is a non-goal for v1.

## 8. Risks
1. **The format drifts** (many versions a month). Mitigation: unknown-shape counters, every field read with `.get`, `doctor` shows versions, and fixtures are named after the CC version they mimic.
2. **Inline scripts and `sed -i` are silent writers** (878 + 304 here). We can't replay them, so we mark state UNKNOWN or warn. `verify` will reveal how often this bites.
3. **`originalFile` is null in 63% of Edits**, so Edit chains depend on an earlier full state. Long sessions that started with a ranged Read will be PARTIAL/UNKNOWN. That is honest, but it hurts coverage.
4. **Path canonicalization mistakes** could merge two different files or split one. Mitigation: lexical only, plus an explicit alias table and tests.
5. **Restore safety bugs** would destroy data. Mitigation: a pure planner, O_EXCL, red-team, and hypothesis tests.
6. **Retention**: the logs vanish after about 30 days. `doctor` warns, and the README is upfront about it.

## 9. Open questions
1. `cleanupPeriodDays` default = 30? The local evidence fits (oldest session ≈ 31 days) but we can't prove it offline. Should doctor say "unset (Claude Code default, documented as 30)"? Needs a doc check.
2. ~~Should the in-place default root be `$HOME`, or require `--project`?~~ Resolved: require `--project` (R9).
3. Do file-history blobs match the transcript bytes exactly? The verifier will measure this in Phase 4.
4. MultiEdit / NotebookEdit / PDF shapes don't occur in these logs. Their fixtures come from public schema knowledge and are marked "unverified on real logs".
5. Should `edited_text_file` attachments (outside changes) degrade state to UNKNOWN? Proposed: yes, unless the snippet proves otherwise.

## 10. Revisions after Plan-critic review (binding: these override §1–9 where they conflict)

**Correctness (worst failure = a wrong "exact")**
- R1 Bash errors: the error rule applies to Write/Edit/MultiEdit/Read/NotebookEdit only. Parsed Bash events still apply when `is_error`/`interrupted` (in `rm x && grep y`, the rm ran). A heredoc FULL under an error/interrupt becomes UNKNOWN. `run_in_background` events carry the warning "applied asynchronously".
- R2 Disagreement is never just a warning. If HUNKS conflict with a PATCH result → UNKNOWN. A file-history blob is disk truth at `backupTime`: it **replaces** the transcript state (warning "changed outside Claude" if it differed). If `userModified: true` → apply `structuredPatch`, not the input strings. Prefer `toolUseResult.oldString/newString` over the input.
- R3 A tool_use with no tool_result → `Version.confirmed=False`. `best`/`version_at` skip unconfirmed versions. Old subagent results with text but no `toolUseResult` count as confirmed when the text isn't an error.
- R4 Known outside writers produce UNTRACKED events (state UNKNOWN): an `edited_text_file` attachment, `staleReadFileStateHint`, a tracked path appearing as a literal token in an inline script, or any Bash command that is not a known read-only command (`cat head tail less grep rg ls wc file stat diff git diff/log/show/status sed -n awk(no -i) find(no -delete/-exec)`). `best` still falls back to the last true EXACT. (Resolves open question 5: yes.)
- R5 Read is FULL only if `toolUseResult.type == "text"`, `startLine == 1`, `numLines == totalLines`, and not `truncatedByTokenCap`. The fallback without `toolUseResult` is FULL only if there is no offset/limit, it has < 2000 lines, and every line matches the prefix pattern. `verify` reports the match % **per Source** (`VerifyReport.by_source`). At equal timestamps a Write/originalFile beats a Read.
- R6 Ordering: within a transcript, line order. Across transcripts, a k-way merge by ts. An event is timed at its **tool_result** line, so parallel tool_uses take effect in result order. The "2 s skew" rule is dropped.
- R7 Bash targets: `mv a dir` → `dir/a` only if `dir` ends with `/`, there are several sources, `-t` is used, or `dir` is a known directory prefix of tracked paths. Otherwise the destination is UNKNOWN. Globs match per component (`PurePath.match` semantics), never with `*` crossing `/`.
- R8 Rewind/branch barrier (stretch for v1): if a session's `parentUuid` chain forks, files touched only on the abandoned branch get an UNKNOWN barrier at the fork's time.

**Safety**
- R9 Every mode refuses any target at or under the resolved `claude_dir` (`SKIP_CLAUDE_DIR`). `--in-place` **requires `--project`**, and only targets under it are allowed. `--in-place-root` is dropped. (Resolves open question 2.)
- R10 Writes: on POSIX, a dir_fd walk from `os.open(root, O_DIRECTORY)`: per component, `mkdir(name, dir_fd=)` then `open(name, O_DIRECTORY|O_NOFOLLOW, dir_fd=)`, and finally `O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW` with `dir_fd`. On Windows (no O_NOFOLLOW/dir_fd): `lstat` each component, refuse reparse points/symlinks, then `O_EXCL`.
- R11 Unsafe components: Windows reserved names (`CON PRN AUX NUL COM1-9 LPT1-9`, with any extension), `: < > " | ? *`, control chars, trailing dot/space → escaped as `%XX` in the mirrored name (the original path is reported). UNC → `root/UNC/host/share/...`. Components longer than 255 bytes → SKIP_UNSAFE at plan time.
- R12 Collisions: `plan_restore` groups targets by NFC + casefold (on darwin/win32) and detects file-vs-dir clashes. Later duplicates get `.unrm-dupN`. Engine path keys are grouped the same way, and the display shows the newest spelling.
- R13 Overwrite: `os.link(target, bak)` (fails if bak exists, so no silent bak replacement), then write a temp file in the same dir + `os.replace`, keeping the mode. `apply_plan` returns every item with `.error` on failure and continues with the rest.

**API (already applied to the stubs)**
- `scan(..., progress)` takes a callback; it may raise to cancel. `api.content(rec, v)` materializes bytes. `Version.content` may be None to bound memory; `Version.size/sha256/confirmed` are added. `ScanStats.skipped` counter. `DiskStatus.MATCH = "match"`. `plan_restore(..., claude_dir=, project=)`.

**Speed**
- Target is **≤ 2.0 s warm** for `unrm list` on this machine (tightened after the first bench). Prefilter also skips image-Read result lines without decoding: mark binary by `tool_use_id` via a cheap byte search (`"type":"image"` + `"tool_use_id":"…"`). Disk status is lazy: size first, hash only when the sizes are equal. No process pool.

**Cut from v1**
- NotebookEdit → recorded as source NOTEBOOK_EDIT with state UNKNOWN (0 real uses; shape unverified).
- PATCH on PARTIAL → UNKNOWN. PARTIAL comes only from the union of ranged Reads.
- Explicit verbs kept: rm, mv/git mv, cp, sed -i, `>`/`>>`/tee, quoted heredoc, git checkout --/git restore. Everything else goes through the R4 catch-all.
- The realpath symlink alias table is dropped (the `/private` aliases are kept). Fuzzy matching is substring + glob only.

**Still open**
1. `cleanupPeriodDays` default: verify against the Claude Code docs during Phase 5 (one doc lookup). Until then doctor says "unset — Claude Code default (30 days per docs; unverified)".
2. Read trailing-newline fidelity and file-history blob fidelity: measured by `verify` per source in Phase 4.
3. MultiEdit/NotebookEdit/PDF shapes: fixtures are marked "unverified on real logs".
