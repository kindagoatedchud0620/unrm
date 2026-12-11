# Claude Code log format: what is really on disk

Gathered on 2026-12-11 (around 04:40Z) from one machine's `~/.claude/`, opened read-only. Every number below comes from a
script run against the live logs. The logs kept growing while the scripts ran, so totals differ a little
between sections (for example 102,123 lines in the first pass and 102,319 by the last). Claude Code versions seen: 2.1.319 to 2.1.345.
All values are redacted: paths become `/Users/<user>/<project>/...`, and text becomes `<redacted N chars>`.

Scratch scripts (not committed): `/private/tmp/claude-501/s/966420410422/scratchpad/scout/`.

---

## 1. Folder layout

```
~/.claude/projects/<encoded-cwd>/
    <sessionId>.jsonl                               124  main transcripts
    <sessionId>.desktop-released.json                 2  {v, reason, releasedAt}
    <sessionId>/subagents/agent-<id>.jsonl          326  subagent (sidechain) transcripts
    <sessionId>/subagents/agent-<id>.meta.json      272  {agentType, description, model, toolUseId, spawnDepth, finished, ...}
    <sessionId>/subagents/agent-<id>.prefix.json     44  {v, by, outlines, state}
    <sessionId>/subagents/model-calls/calls.jsonl.record  2  JSONL of attachment-type records
    <sessionId>/custom-title.json                    13  {customTitle[, at, by]}
    <sessionId>/tool-results/*.txt|*.jpg|*.png|*.json 53/61/11/2  large tool outputs spilled to disk
    memory/*.md                                      10  per-project memory notes
```

- There are 450 `.jsonl` transcripts (124 main and 326 subagent), and none is empty. They hold 724 MB in total (`du` reports 709M for `projects/`).
- **No `journal.jsonl` exists anywhere under `~/.claude`.** The only file named that way is unrelated code in a skill. There are also **no `subagents/workflows/*/` directories** on this machine. A parser should accept both layouts but should not expect either one.
- Some other files look like logs but are not transcripts:
  - `~/.claude/history.jsonl` has 479 lines of `{display, pastedContents, project, sessionId, timestamp[, inlinePastes]}`. It is the prompt history.
  - `~/.claude/sessions/` holds per-process `{peerToken, pidDomain, procStart}` files plus `.key` files.
- The `meta.json` sidecar has `toolUseId`, which links a subagent file to the `Agent` tool_use in its parent. 272 sidecars exist for 326 subagent files, so **54 subagent transcripts have no sidecar**.
- `tool-results/` holds spilled output. 53 Bash results point at it through `toolUseResult.persistedOutputPath`, and those are the `.txt` files. The images come from MCP browser tools.

### How the project directory name is encoded

The name is `re.sub(r'[^A-Za-z0-9]', '-', cwd)`, so `/Users/<user>/my_proj.v2` becomes `-Users-<user>-my-proj-v2`.

- **The encoding is lossy.** `/`, `.`, `_`, space and `-` all become `-`. 27 of the 45 distinct cwds contain a character other than `[A-Za-z0-9/]`, so their names cannot be decoded. No two cwds collided on this machine. The longest directory name is 178 characters.
- The directory is not always the record's `cwd`. For 366 of 450 files, the first `cwd` in the file encodes to the directory name. 81 files have no `cwd` at all that encodes to their directory, because the session moved: there are 898 `relocated` records `{relocatedCwd}`, and 359 of them point elsewhere.
- **Do not decode the directory name. Use each record's own `cwd`.**

## 2. Top-level record types

Total lines: 102,123. Every line is valid JSON. Each record type is listed with its count and the keys it always carries.

| type | n | keys always present (beyond `type`) | missing `timestamp` |
|---|---:|---|---:|
| assistant | 19,754 | message, uuid, parentUuid, timestamp, cwd, sessionId, version, isSidechain, gitBranch, entrypoint, userType | 0 |
| attachment | 18,096 | attachment, + same envelope as assistant | 0 |
| user | 12,957 | message, + same envelope (`toolUseResult` is optional) | 0 |
| api-request | 10,205 | id, params, timestamp, sessionId, version, shapeHash, requestDigest, cacheControl, keep, tail, querySource | 0 |
| api-request-blob | 6,490 | hash, message, sessionId | **6,490** |
| data-flow-records | 5,201 | records, sessionId, v | 5,201 |
| last-prompt | 3,848 | leafUuid, sessionId | 3,848 |
| atis-latch | 3,802 | atis, sessionId | 3,802 |
| queue-operation | 3,741 | operation, timestamp, sessionId | 0 |
| session-owner | 2,630 | accountUuid, organizationUuid, sessionId | 2,630 |
| ai-title | 2,068 | aiTitle, sessionId | 2,068 |
| mode | 2,058 | mode, sessionId | 2,058 |
| permission-mode | 1,765 | permissionMode, sessionId | 1,765 |
| system | 1,724 | subtype, + full envelope | 0 |
| api-request-route | 1,601 | credential, provider, sessionId | 1,601 |
| custom-title | 1,158 | customTitle, sessionId | 1,158 |
| agent-name | 1,124 | agentName, sessionId | 1,124 |
| **file-history-snapshot** | 961 | messageId, snapshot, isSnapshotUpdate | **961** (the time is inside `snapshot.timestamp`) |
| relocated | 898 | relocatedCwd, sessionId | 898 |
| bridge-session | 515 | bridgeSessionId, lastSequenceNum, sessionId | 515 |
| tools-used | 500 | tools, sessionId | 500 |
| api-request-shape | 494 | shape, shapeHash, timestamp, sessionId, version | 0 |
| **file-history-delta** | 231 | messageId, snapshotMessageId, timestamp, trackingPath, backup | 0 |
| cost-state | 168 | totalCostUSD, totalLinesAdded, modelUsage, ... | 168 |
| artifact-autoreact-ledger | 99 | accountUuid, artifacts, v | 99 |
| derived-from | 23 | sessions, v | 23 |
| data-flow-incomplete | 9 | codes, v | 9 |
| artifact-comment-monitor | 3 | artifacts, v | 3 |

- **Only `assistant`, `user`, `attachment` and `system` records carry the full envelope**: `uuid`, `parentUuid`, `cwd`, `sessionId`, `version`, `isSidechain`, `gitBranch` and `timestamp`.
- `file-history-snapshot` and `file-history-delta` records have no `sessionId` and no `cwd`. Take both from the file they sit in.
- `system` subtypes: stop_hook_summary 744, turn_duration 653, away_summary 175, api_error 44, local_command 44, informational 29, compact_boundary 18, scheduled_task_fire 17.
- `isSidechain` is false in all 37,510 records in main files and true in all 15,064 records in subagent files.
- Records vary a lot in their keys: `user` records have 209 distinct key sets and `assistant` records have 169. Read keys defensively.
- `message.content` is a string in 2,956 `user` records and a list everywhere else.

### `api-request-blob` holds a second copy of the conversation

`api-request-blob.message` is `{role, content[, output_config]}`. It repeats tool_use blocks with their full inputs: 2,753 tool_use blocks, **every one of which also appears in an `assistant` record**. It also repeats 1,648 tool_result blocks. Two consequences:

- **Count and reconstruct from `assistant` and `user` records only.** Otherwise every operation is counted twice.
- A blob line can be huge. The longest line is 1.8 MB and is an api-request-blob. 77 lines are over 1 MB: 59 `user` and 18 `api-request-blob`.

## 3. tool_use inputs that touch files

These counts come from `assistant` records only. There are 8,098 unique tool_use ids. Bash has 6,210 calls, Read 975, Edit 340, Write 532, and lowercase `bash` 8.

| tool | input key sets (count) |
|---|---|
| Write | `{file_path, content}` 519; **`{path, file_text}` 7; `{path, content}` 6** (malformed; see note) |
| Edit | `{file_path, old_string, new_string, replace_all}` 340. `replace_all` is always present and is `false` in all 340. |
| Read | `{file_path}` 861; `{file_path, offset, limit}` 57; `{file_path, limit}` 44; `{file_path, allow_large}` 6; `{file_path, offset}` 5; `{file_path, pages}` 2 (PDF) |
| Bash | `command`, plus optional `description`, `timeout` and `run_in_background` (8 combinations) |
| bash (lowercase) | `{command}` 8 |
| MultiEdit / NotebookEdit | **0 uses** on this machine |

- The 13 Write calls with `path` came from versions 2.1.319 and 2.1.326. Their tool_results come back as `<tool_use_error>` strings with no `is_error` flag, and they wrote nothing. Ignore them.
- Some MCP tools write somewhere other than the local disk: `mcp__claude_ai_Google_Drive__create_file` was used once with `{base64Content, contentMimeType, title, ...}`. `SendUserFile` sends files to the user. No MCP tool's result has a `filePath` key. Treat MCP tools as out of scope for local file rebuilds.

Redacted examples:
```json
{"type":"assistant","message":{"content":[{"type":"tool_use","id":"toolu_<id>","name":"Write","input":{"file_path":"/Users/<user>/<project>/<file>","content":"<redacted 2,140 chars>"}}]}, "...envelope": "..."}
{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Edit","input":{"file_path":"/Users/<user>/<project>/<file>","old_string":"<redacted 80 chars>","new_string":"<redacted 120 chars>","replace_all":false}}]}}
{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Read","input":{"file_path":"/Users/<user>/<project>/<file>","offset":200,"limit":100}}]}}
```

## 4. tool_result blocks and `toolUseResult`

### `is_error`
- **Write, Edit and Read results usually leave `is_error` out entirely** (absent: Write 520, Edit 334, Read 973). On failure it is `true` (Write 12, Edit 6, Read 2). `false` never appears for these tools.
- **Bash always sets it**: `false` 6,013, `true` 196.
- On an error, the content and the top-level `toolUseResult` are both plain **strings**, such as `"Error: <redacted>"` or `<tool_use_error>...</tool_use_error>`. String counts: Write 12, Edit 6, Read 2, Bash 196.
- Rule for parsers: a result is an error if `is_error is True` or if `toolUseResult` is a `str`.

### `toolUseResult` is sometimes missing
Main transcripts always carry `toolUseResult` on tool_result user records. **Subagent transcripts from versions 2.1.326 (770 results) and 2.1.331 (58 results) carry none**: Bash 529, Edit 116, Read 126, Write 69, other 147. From 2.1.332 on, subagent files have it. For those older subagent files, the tool_use input is the only source.

### Write: `toolUseResult` (461 records: 449 dicts, 12 error strings)
Keys: `{type, filePath, content, originalFile, structuredPatch, userModified}` (446). 3 records also have `memdirStamped`.

| type | originalFile |
|---|---|
| `create` (391) | always `null` |
| `update` (59) | a string 53 times, **`null` 6 times** |

`userModified` was false in all 449. The `content` field holds the full written text. The tool_result message content is a one-line confirmation, not the file.
```json
{"type":"user","toolUseResult":{"type":"update","filePath":"/Users/<user>/<project>/<file>","content":"<redacted 812 chars>","originalFile":"<redacted 790 chars>","structuredPatch":[{"oldStart":1,"oldLines":5,"newStart":1,"newLines":6,"lines":["<redacted>"]}],"userModified":false}}
```

### Edit: `toolUseResult` (224 records: 218 dicts, 6 error strings)
Keys: `{filePath, oldString, newString, originalFile, structuredPatch, userModified, replaceAll}`. 153 records add `contentNotInModelContext: true`, and 8 add `staleRecovered`. **Edit results have no `type` field.**

| contentNotInModelContext | originalFile is a string | originalFile is null |
|---|---:|---:|
| true | 34 | **119** |
| absent | 47 | 18 |

**`originalFile` is the full file before the edit, but it is `null` in 137 of 218 Edit results.** A rebuild cannot rely on it. To rebuild after an edit, apply `oldString` to `newString` on top of a known earlier state.

`structuredPatch` hunks look like `{oldStart, oldLines, newStart, newLines, lines[]}` (368 hunks across Write and Edit). The lines carry unified-diff prefixes `" "`, `"-"`, `"+"`.

### Read: `toolUseResult` (849 records: 847 dicts, 2 error strings)
- `{type:"text", file:{filePath, content, numLines, startLine, totalLines}}` 569, plus 1 with `truncatedByTokenCap`.
- `{type:"image", file:{base64, type, originalSize, dimensions}}` 277.
- No PDF or notebook shape was seen. The 2 `pages` reads did not produce a dict result.

**The tool_result message content uses `N\t<line>`. That is a tab after the number, with no padding and no `→` arrow.** All 121,209 prefixed lines sampled have this form, and none uses `     1→`. Joining `f"{startLine+i}\t{line}"` over `toolUseResult.file.content.split("\n")` reproduces the message content **exactly in 570 of 570** text reads.

- **`toolUseResult.file.content` is raw text with no prefixes.** No `<system-reminder>` was found inside it or at the end of Read message content (0 of 975).
- 103 reads are partial (`totalLines > numLines`), and 52 start after line 1. Do not treat those as the full file.
- Image reads put a `list[{type:"image", source:{media_type, data}}]` in the message content (png 196, jpeg 84). Their text part is empty.
- `attachment` records with `read_truncation_notice` (1) and `compact_file_reference` (53) mark files that are mentioned but whose content is not included.

```json
{"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":"toolu_<id>","content":"1\t<redacted>\n2\t<redacted>\n..."}]},"toolUseResult":{"type":"text","file":{"filePath":"/Users/<user>/<project>/<file>","content":"<redacted 3,400 chars>","numLines":120,"startLine":1,"totalLines":120}}}
```

### Bash: `toolUseResult` (5,664 records: 5,468 dicts, 196 error strings)
Base keys: `{stdout, stderr, interrupted, isImage, noOutputExpected}` (4,901). The optional keys matter for rebuilds:
- **`bashEditDiff`** (63 records) is `{files:[{filePath, hunks:[{oldStart, oldLines, newStart, newLines, lines}]}], moreFiles:int, changedFiles?:[str], screened?, shared?, unavailable?}`. **Claude Code records diffs for files a Bash command changed.** That is a direct rebuild source for `sed -i`, heredoc writes and similar commands.
- `persistedOutputPath` and `persistedOutputSize` (51): stdout was moved to `<session>/tool-results/*.txt`.
- `gitOperation` (34): `{branch}`, `{push}` or `{commit}`.
- `staleReadFileStateHint` (90), `returnCodeInterpretation`, `backgroundTaskId`, `hiddenRunFailure`.

### Other file-related records
- `attachment.type == "edited_text_file"` (225) is `{filename, snippet, rereadEntry:{contentHash, contentLength, timestamp}}`. It appears when the **user or another process changed a file Claude had read**. In 54 of them the snippet uses the `N\t` line-number format. It shows changes made outside Claude.
- `attachment.type == "file"` (8) is `{filename, displayPath, content:{type, file:{...}}, savedCopyFraming}`. It holds an @-mentioned file's content.

## 5. Bash commands that change files

These are regex counts over 6,221 Bash and bash commands from `assistant` records. Two columns are shown. "raw" matches the whole command string. "outside" first removes heredoc bodies and quoted strings, which drops false hits such as the word "truncate" inside a heredoc. The patterns are approximate.

| pattern | raw | outside heredoc/quotes |
|---|---:|---:|
| `rm` (any) | 286 | 279 |
| `rm -r` / `rm -rf` | 182 | 181 |
| `mv` | 36 | 18 |
| `cp` | 137 | 127 |
| `git clean` | 2 | 0 |
| `git checkout [ref] -- <path>` | 16 | 14 |
| `git restore` | 14 | 8 |
| `git reset --hard` | 3 | 1 |
| `git stash` | 29 | 27 |
| `sed -i` | 304 | 304 |
| `perl -pi` | 12 | 11 |
| `> file` (not /dev/null, not `2>&1`) | 1,540 | 684 |
| `>> file` | 335 | 266 |
| `cat > f` / `cat <<` heredoc writes | 672 | 672 |
| `tee` | 15 | 15 |
| `truncate` | 12 | 0 |
| `find ... -delete` | 7 | 6 |
| `unlink` | 1 | 0 |
| `python3 - <<EOF` scripts containing `open(` and `write` | — | 878 |

Redacted structural examples:
```
rm -rf <path>
rm -f <file> && ls && du -sh <file> <file>
cd <path> && sed -i '<s>' '<s>' <file> && grep -n "<s>" <file>
cat > <path> <<'EOF' ... EOF
python3 - <<'PY'  p="<path>"; s=open(p).read(); s=s.replace("<s>","<s>"); open(p,"w").write(s)  PY
git checkout -- <path> && git add -A && git commit -q -F - <<'EOF' ... EOF
git mv -f <path> <path> 2>/dev/null || mv <path> <path>
find <path> -name "<s>" ! -name "<s>" -delete
```

**878 Bash commands are inline Python scripts that rewrite files**, more than all `sed -i` and `>` redirects combined. Their file contents are never logged, unless a `bashEditDiff` happens to cover them.

## 6. file-history

**Layout.** `~/.claude/file-history/<sessionId>/<hash16>@v<N>` contains 27 directories, and 26 of them match a session `.jsonl`. There are 485 files: 476 backups plus 9 `starter.json` files shaped `{by, now, unsent}`. Version numbers in file names run from v1 to v7 and above (v2 has 183 files, v3 has 78, and so on).

**Hash scheme.** `hash16 = sha256(absolute_path).hexdigest()[:16]`. The absolute path is `join(realParentDir, basename(trackingPath))`, and this matched **all 5,197 non-null references**. Each hash maps to exactly one path (149 hashes).

**Linking a backup to its original path.** Yes, this works through the snapshot records. The keys of `trackedFileBackups` are usually **relative** to the session cwd: 5,056 relative and 520 absolute. Each entry carries `realParentDir`, the absolute parent directory, so the path can always be resolved.

**Backup contents.** All 476 files are valid UTF-8 with no NUL bytes, no CRLF and no JSON wrapper. They look like raw file bytes. Content was not compared byte-for-byte against the transcripts.

**`file-history-snapshot`** (961 records, all with `isSnapshotUpdate: false`):
```json
{"type":"file-history-snapshot","messageId":"<uuid>","isSnapshotUpdate":false,
 "snapshot":{"messageId":"<uuid>","timestamp":"2026-..Z","hasUntrackedChanges":false,
   "trackedFileBackups":{"<relative/or/abs path>":{"backupFileName":"<hash16>@v3","version":3,"backupTime":"2026-..Z","realParentDir":"/Users/<user>/<project>/<dir>"}}}}
```
- `hasUntrackedChanges` appears in 280 of 961 snapshots.
- Snapshots are cumulative: 5,576 backup entries in total.
- **`backupFileName: null` appears 415 times.** This means the file did not exist yet when the snapshot was taken, so the "before" state is "absent".

**`file-history-delta`** (231 records; does not appear in older docs):
```json
{"type":"file-history-delta","messageId":"<uuid>","snapshotMessageId":"<uuid>","timestamp":"...","trackingPath":"<rel path>","backup":{"backupFileName":null,"version":1,"backupTime":"...","realParentDir":"/Users/<user>/<project>"}}
```
195 deltas have `backupFileName: null` and 36 have a backup name.

**Missing backups.** **440 of 5,197 referenced backup files no longer exist on disk.** Expect missing references.

## 7. Retention

- `~/.claude/settings.json` **has no `cleanupPeriodDays`** (its keys are permissions, model, hooks, statusLine and so on). There is no `settings.local.json`. So the default applies.
- The oldest timestamp in any transcript is **2026-11-09T23:38:38Z** and the newest is 2026-12-11T04:40Z. The scan ran on 2026-12-10/11 local time.
- No session is older than about 31 days. This fits a default cleanup of about 30 days pruning older sessions. Be careful with this conclusion: it is a timing match, not proof.

## 8. Versions

Record counts by `version` (only enveloped records and `api-request*` records have this field):

| version | records | | version | records |
|---|---:|---|---|---:|
| 2.1.319 | 11,979 | | 2.1.335 | 5,006 |
| 2.1.321 | 640 | | 2.1.336 | 786 |
| 2.1.325 | 1,356 | | 2.1.337 | 18,152 |
| 2.1.326 | 13,360 | | 2.1.339 | 1,305 |
| 2.1.331 | 2,919 | | 2.1.341 | 706 |
| 2.1.332 | 6,034 | | 2.1.345 | 307 |
| 2.1.334 | 732 | | | |

Format differences that matter here:
- **Subagent `toolUseResult` exists only from 2.1.332 on.** It is absent in 2.1.326 and 2.1.331 (section 4).
- `agentId` first appears in 2.1.326, and `dataFlowOn` and `rowSource` in 2.1.331.
- `account`, `thread` and `echoWireToolInputs` (on `api-request`) first appear in 2.1.332 to 2.1.335.
- `toolResultScreened` first appears in 2.1.334 and `toolLimits` in 2.1.337.
- The malformed Write `{path, ...}` calls happened only in 2.1.319 and 2.1.326.
- Many keys appear in only some versions, such as `isCompactSummary` and `logicalParentUuid` (2.1.326 to 2.1.337). The full list is printed by `survey2.py`.
- Within this range of versions, the core tool_use and toolUseResult shapes for Write, Edit, Read and Bash did not change.

## 9. Encoding and line endings

- No line in the logs is invalid UTF-8 (0 of 102,123), and every line parses as JSON.
- **No CRLF appears** in any of 646 Write `content` values (this count includes blobs) or in any Edit old_string or new_string. No CRLF appears in `toolUseResult.file.content` or in file-history backups either. CRLF fixtures will therefore be synthetic and untested against real logs.
- The longest line is **1,800,262 bytes** (api-request-blob). 77 lines are over 1 MB.
- Bytes by record type: user 257 MB, attachment 194 MB, api-request-blob 127 MB, assistant 82 MB, api-request-shape 34 MB.

## 10. Duplicate uuids

- 45,221 distinct uuids exist, and **6,066 of them appear in more than one file**. Copies by file kind:

  | where the copies are | uuids |
  |---|---:|
  | 2 main files | 3,269 |
  | 3 main files | 710 |
  | 2 subagent files | 1,553 |
  | 3 subagent files | 534 |

- **All 7,310 repeat copies are byte-identical** to their first copy. These are resumed or forked sessions that copy their history.
- **Deduplicate by uuid** (or by tool_use id). Otherwise every Write or Edit in a forked session is applied two or three times.
- 23 `derived-from` records `{sessions, v}` record which sessions were forked from which.

## 11. Speed baseline

The data is 450 files, about 102.3k lines and 724 MB, with a warm cache (one cold run noted).

| step | stdlib `json` (Python 3.14) | `orjson` (`unrm/.venv`) |
|---|---:|---:|
| (a) read every line, no parsing | 0.21 s (0.39 s cold) | 0.21 s |
| (b) parse every line | 1.42 s | **0.90 s** |
| (c) prefilter `b'"tool_use"'` / `b'toolUseResult'` / `b'file-history-snapshot'`, then parse | 1.07 to 1.14 s | 0.90 s |

- **29.5%** of lines pass the prefilter (30,130 of 102,306). Adding `b'file-history-'`, to catch delta records too, gives 29.7%.
- The prefilter barely helps. The lines that pass are the big ones: `user` lines with `toolUseResult`, and api-request-blob lines that also contain `"tool_use"`. A cheaper filter would also skip lines starting with `{"type":"api-request` (blobs repeat the conversation anyway). This was not measured.
- `orjson` imports in `.venv` and is about 1.6 times faster at parsing everything.
- A full scan takes about 1 second either way, so a two-pass design is affordable.

---

## Surprises: things that will break a rebuild engine

1. **No `journal.jsonl` and no `workflows/` directory exist on this machine.** The expected layout was partly wrong.
2. **Read output is `N\t` (a tab), not `     N→`.** `toolUseResult.file.content` is the raw text, and rebuilding the message from it matches exactly.
3. **`api-request-blob` repeats every tool_use and some tool_results.** Counting those blocks doubles every operation.
4. **6,066 uuids are copied byte-for-byte into resumed or forked session files.** Without deduplication, edits are applied two or three times.
5. **`Edit.originalFile` is null in 63% of Edit results** (137 of 218), and `Write update` has a null `originalFile` 6 times. The full "before" state is often missing.
6. **Subagent transcripts from 2.1.326 and 2.1.331 have no `toolUseResult`.** Only the tool_use input exists there, with no confirmation of success apart from the result text.
7. `is_error` is absent, not `false`, on successful Write, Edit and Read results. Errors also show up as a `toolUseResult` that is a string.
8. Partial reads (offset or limit, `totalLines > numLines`, `truncatedByTokenCap`) must not be mistaken for full-file snapshots.
9. **`trackedFileBackups` keys are mostly relative paths.** Resolve them with `realParentDir`; for backups, the record `cwd` is not reliable. `backupFileName: null` means "did not exist".
10. 440 referenced backup files are missing, and file-history records have no sessionId or cwd of their own.
11. **The project directory encoding is lossy, and 81 files never use a cwd matching their directory** (sessions that were relocated). Always use each record's `cwd`.
12. Edit has no `type` field, while Write has `create`/`update` and Read has `text`/`image`. Do not dispatch on `toolUseResult.type` alone. Use the tool name from the matching tool_use id.
13. Some Write calls are malformed (`path`/`file_text`) and some Bash calls use lowercase `bash`. Normalize tool names, and drop calls that failed.
14. **`bashEditDiff` exists and gives per-file hunks for Bash commands that changed files.** It is a rebuild source on top of Write and Edit. Similarly, `attachment.edited_text_file` marks changes made outside Claude.
15. **878 inline Python rewrite scripts and 304 `sed -i` commands** change files without logging the content.
16. Lines can reach 1.8 MB, so do not use readers with a fixed line length.

## Open questions

- Is `cleanupPeriodDays` really 30 by default? The oldest-session timing (about 31 days) suggests it, but the docs were not checked (no network).
- Are file-history backups byte-for-byte equal to the transcript's Write content, or Edit's originalFile, at the same version? Encoding was checked, but the content was not compared.
- Does `bashEditDiff` include the full file or only hunks? Only hunks were seen. What do `screened`, `shared` and `unavailable` mean?
- Does Claude Code ever truncate long project directory names? The longest is 178 characters and no truncation was seen. Long paths were not tested.
- What do `toolUseResult` shapes look like for PDF reads (`pages`), notebook reads, NotebookEdit and MultiEdit? None appear in these logs, so fixtures would be guesses.
- Does `isSnapshotUpdate: true` exist in other versions? It is false in all 961 snapshots here, and `file-history-delta` may have replaced it.
- The 54 subagent transcripts without `meta.json`: are they linked to their parent only through `agentId` or `sourceToolUseID`?
