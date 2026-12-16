"""Stream transcripts, decode the few records that matter, pair tool calls, emit events.

Design §1.2-1.3 with R1 (errors), R3 (unconfirmed), R4 (outside writers), R5 (Read), R6
(event timed at its tool_result line).
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import orjson

from unrm.engine import bash, filehistory
from unrm.engine.api import Origin, ScanStats, Source
from unrm.engine.paths import canon
from unrm.engine.replay import Ev

# A line is decoded only if wanted() says so; everything else is "seen, not needed".
# Tool results always carry a "tool_result" block (toolUseResult, staleReadFileStateHint and
# bashEditDiff ride on those lines). Record types sit at the start of the line, and the
# edited_text_file attachment type within its first few hundred bytes.
FILE_PATH_KEYS = (b'"filePath"', b'"file_path"')


KNOWN_TYPES = frozenset(
    [
        "assistant",
        "user",
        "attachment",
        "system",
        "api-request",
        "api-request-blob",
        "data-flow-records",
        "last-prompt",
        "atis-latch",
        "queue-operation",
        "session-owner",
        "ai-title",
        "mode",
        "permission-mode",
        "api-request-route",
        "custom-title",
        "agent-name",
        "file-history-snapshot",
        "relocated",
        "bridge-session",
        "tools-used",
        "api-request-shape",
        "file-history-delta",
        "cost-state",
        "artifact-autoreact-ledger",
        "derived-from",
        "data-flow-incomplete",
        "artifact-comment-monitor",
        "summary",
    ]
)
FILE_KEYS = ("filePath", "file_path", "filename", "path", "trackingPath", "notebook_path")
FILE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "Read", "NotebookEdit"})
_PREFIX = re.compile(r"^\s*(\d+)(?:\t|→)(.*)$", re.S)
_REMINDER = re.compile(r"\n*<system-reminder>.*?</system-reminder>\s*\Z", re.S)
# RT-31: start only at a drive prefix or a run start, so a run without '/' fails once, not at every
# offset (linear; same matches as before, incl. a drive letter mid-run)
_HINT_PATH = re.compile(r"(?:[A-Za-z]:|(?<![\w./~+@%-]))[\w.~+@%-]*/[\w./~+@%-]+")
_MISSING = object()
READ_LINE_CAP = 2000
DUP_CONFLICT = "a duplicate record with the same id but different content was ignored"
LOSSY_READ = "read showed replacement characters; file is probably not UTF-8"
# files Claude Code rewrites on its own (settings, its JSON state), outside any tool call
_REWRITTEN = re.compile(r"/\.claude/[^/]+\.json$")
REWRITTEN = "Claude Code itself rewrites this file (e.g. settings changes); state unknown"
LOSSY_EDIT = (
    "edited text showed replacement characters or a byte-order mark; file is probably not"
    " UTF-8 (e.g. latin-1 or UTF-16), state unknown"
)
_CUT_MARKS = ("[truncated]", "... (truncated)")


def _unknown_with_path(line: bytes) -> bool:
    """A record type we don't know that names a file: decode it so unknown_shapes counts it.
    Spaced JSON (not what Claude Code writes) fails safe: any file-path key means decode."""
    if not line.startswith(b'{"type":"'):
        return b'": ' in line[:200] and any(k in line for k in FILE_PATH_KEYS)
    end = line.find(b'"', 9)
    return (
        end > 0
        and line[9:end].decode("utf-8", "replace") not in KNOWN_TYPES
        and any(k in line for k in FILE_PATH_KEYS)
    )


def _fingerprint(data: bytes) -> int:
    """Cheap identity for duplicate checks: length plus both ends.
    shortcut: a same-length change only in the middle of a >16 KiB line is missed."""
    return hash((len(data), data[:8192], data[-8192:]))


def parse_ts(v: Any) -> datetime | None:
    if not isinstance(v, str):
        return None
    try:
        d = datetime.fromisoformat(v[:-1] + "+00:00" if v.endswith("Z") else v)
        return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
    except (ValueError, OverflowError):  # unparsable or out of range after the UTC shift
        return None


def strip_read_prefixes(text: str) -> tuple[int, list[str]] | None:
    """Fallback Read output -> (first line number, raw lines), or None if any line lacks
    an `N\\t` / `     N→` prefix or the numbering isn't consecutive. Trailing
    <system-reminder> blocks are removed first."""
    text = _REMINDER.sub("", text)
    out: list[str] = []
    first = expect = -1
    for line in text.split("\n"):
        m = _PREFIX.match(line)
        if m is None:
            return None
        n = int(m.group(1))
        if first < 0:
            first = expect = n
        if n != expect:
            return None
        expect += 1
        out.append(m.group(2))
    return first, out


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            t for b in content if isinstance(b, dict) and isinstance(t := b.get("text", ""), str)
        )
    return ""


def _has_image(content: Any) -> bool:
    return isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") == "image" for b in content
    )


def _s(d: Any, key: str) -> str | None:
    v = d.get(key) if isinstance(d, dict) else None
    return v if isinstance(v, str) else None


_SKIP_TYPES = (b"api-request", b'data-flow-records"')
_NOOP_GIT = {
    "pull": ("Already up to date.", "Already up-to-date."),
    "stash": ("No local changes to save", "No stash entries found."),
}


class Scanner:
    def __init__(self, claude_dir: Path, stats: ScanStats) -> None:
        self.claude_dir = claude_dir
        self.home = canon(str(claude_dir.parent))  # the logs' owner's home: ~/.claude's parent
        self.fh_root = os.path.realpath(claude_dir / "file-history")
        self.stats = stats
        self.uuids: dict[str, int] = {}  # uuid -> hash of its first line
        self.results: set[str] = set()
        self.block_hash: dict[str, int] = {}  # tool_use_id -> hash of its first block(s)
        self.conflicts: set[str] = set()  # uuids / tool_use_ids whose duplicates disagree
        self.fh_seen: set[tuple[Any, ...]] = set()
        self.missing_blobs: set[tuple[str, str]] = set()
        # tool_use_id -> (name, input, cwd, ts, ots, tidx, line, block, rec, session, transcript)
        self.pending: dict[str, tuple[Any, ...]] = {}
        self.per: list[list[Ev]] = []

    # --- streaming ------------------------------------------------------------
    def scan_file(
        self, path: Path, session_id: str, tick: Callable[[], None] | None = None
    ) -> None:
        st = self.stats
        evs: list[Ev] = []
        tidx = len(self.per)
        self.per.append(evs)
        last_ts: datetime | None = None
        last_cwd: str | None = None
        loads = orjson.loads
        with open(path, "rb") as f:
            for lineno, line in enumerate(f, 1):
                st.lines += 1
                if b"}" not in line[-3:]:  # truncated or not a JSON object: no decode needed
                    st.garbled += 1
                    continue
                head = line[:64]
                t = line.find(b'"type":"', 0, 256)  # bookkeeping records never carry file ops
                if t >= 0 and line.startswith(_SKIP_TYPES, t + 8):
                    continue
                if not (
                    b'"tool_' in line  # "tool_use" / "tool_result" in one pass over the line
                    or b'"file-history-' in head
                    or b'"file-history-' in line[-160:]  # key order changed: type last
                    or b'"edited_text_file"' in line[:1024]
                    or _unknown_with_path(line)
                ):
                    continue
                try:
                    rec = loads(line)
                except orjson.JSONDecodeError:
                    st.garbled += 1
                    continue
                if not isinstance(rec, dict):
                    st.garbled += 1
                    continue
                st.parsed += 1
                if tick is not None:  # cancel point inside big transcripts (RT-36)
                    tick()
                uuid = rec.get("uuid")
                if isinstance(uuid, str):
                    # real duplicates (resumed/forked sessions) are byte-identical copies
                    h = _fingerprint(line.rstrip())
                    first = self.uuids.get(uuid)
                    if first is not None:
                        st.duplicates += 1
                        if first != h:
                            self._conflict(uuid, rec)
                        continue
                    self.uuids[uuid] = h
                typ = rec.get("type")
                typ = typ if isinstance(typ, str) else repr(typ)
                raw_ts = rec.get("timestamp")
                ts = parse_ts(raw_ts)
                if ts is None and raw_ts is not None:
                    st.skipped["bad_timestamp"] += 1
                if ts is not None:
                    last_ts = ts
                    if st.oldest is None or ts < st.oldest:
                        st.oldest = ts
                    if st.newest is None or ts > st.newest:
                        st.newest = ts
                ver = rec.get("version")
                if isinstance(ver, str):
                    st.cc_versions[ver] += 1
                cwd = rec.get("cwd")
                cwd = last_cwd = cwd if isinstance(cwd, str) else last_cwd
                ctx = (path, lineno, session_id, rec, cwd, ts, ts or last_ts, tidx)
                if typ == "assistant":
                    self._assistant(ctx)
                elif typ == "user":
                    self._user(ctx, evs)
                elif typ == "attachment":
                    self._attachment(ctx, evs)
                elif typ in ("file-history-snapshot", "file-history-delta"):
                    self._file_history(ctx, evs)
                elif typ not in KNOWN_TYPES and any(k in rec for k in FILE_KEYS):
                    st.unknown_shapes[typ] += 1

    def finish(self) -> list[list[Ev]]:
        """Turn tool_uses that never got a result into unconfirmed events (R3)."""
        for tid, (name, inp, cwd, ts, ots, tidx, line, _b, rec, sid, tp) in self.pending.items():
            if name not in ("Write", "Edit", "MultiEdit", "NotebookEdit", "Bash"):
                continue
            self.stats.skipped["unconfirmed"] += 1
            origin = self._origin(tp, line, sid, rec, tid, cwd)
            self._emit(self.per[tidx], name, inp, cwd, {}, _MISSING, origin, ts, ots, False)
        self.pending.clear()
        bad = self.conflicts
        for evs in self.per:
            evs.sort(key=lambda e: e.origin.line if e.origin else 0)
            for e in evs if bad else ():
                o = e.origin
                if o is not None and (o.uuid in bad or o.tool_use_id in bad):
                    e.warnings = (*e.warnings, DUP_CONFLICT)
        return self.per

    def _conflict(self, key: str, rec: Any) -> None:
        """A duplicate id whose content differs from the first copy: keep the first, warn."""
        self.stats.skipped["dup_conflict"] += 1
        self.conflicts.add(key)
        msg = rec.get("message") if isinstance(rec, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        for b in content if isinstance(content, list) else []:
            tid = (b.get("id") or b.get("tool_use_id")) if isinstance(b, dict) else None
            if isinstance(tid, str):
                self.conflicts.add(tid)

    def _dup_block(self, tid: str, b: Any) -> bool:
        """True if tool id tid was seen before (counted); flags it if the block differs."""
        h = _fingerprint(orjson.dumps(b))
        first = self.block_hash.get(tid)
        if first is None and tid not in self.results:
            self.block_hash[tid] = h
            return False
        self.stats.duplicates += 1
        if first is not None and first != h:
            self._conflict(tid, None)
        return True

    # --- records ----------------------------------------------------------------
    @staticmethod
    def _origin(tp: Path, line: int, sid: str, rec: dict[str, Any], tid: Any, cwd: Any) -> Origin:
        return Origin(
            transcript=tp,
            line=line,
            session_id=sid,
            uuid=_s(rec, "uuid"),
            tool_use_id=tid if isinstance(tid, str) else None,
            is_sidechain=rec.get("isSidechain") is True,
            cc_version=_s(rec, "version"),
            cwd=cwd,
        )

    def _assistant(self, ctx: tuple[Any, ...]) -> None:
        tp, line, sid, rec, cwd, ts, ots, tidx = ctx
        msg = rec.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            return
        for bi, b in enumerate(content):
            if not isinstance(b, dict) or b.get("type") != "tool_use":
                continue
            tid, name = b.get("id"), b.get("name")
            if not isinstance(tid, str) or not isinstance(name, str):
                continue
            if self._dup_block(tid, b):
                continue
            name = "Bash" if name == "bash" else name
            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            self.pending[tid] = (name, inp, cwd, ts, ots, tidx, line, bi, rec, sid, tp)

    def _user(self, ctx: tuple[Any, ...], evs: list[Ev]) -> None:
        tp, line, sid, rec, _cwd, ts, ots, _tidx = ctx
        msg = rec.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            return
        blocks = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"]
        tur = rec.get("toolUseResult", _MISSING) if len(blocks) == 1 else _MISSING
        for b in blocks:
            tid = b.get("tool_use_id")
            if not isinstance(tid, str):
                continue
            if tid in self.results:
                # shortcut: a re-used result id is not compared (its tool_use is), add if seen
                self.stats.duplicates += 1
                continue
            self.results.add(tid)
            pend = self.pending.pop(tid, None)
            if pend is None:
                continue
            name, inp, cwd = pend[0], pend[1], pend[2]
            origin = self._origin(tp, line, sid, rec, tid, cwd)
            self._emit(evs, name, inp, cwd, b, tur, origin, ts, ots, True)

    def _attachment(self, ctx: tuple[Any, ...], evs: list[Ev]) -> None:
        tp, line, sid, rec, cwd, ts, ots, _tidx = ctx
        att = rec.get("attachment")
        if not isinstance(att, dict) or att.get("type") != "edited_text_file":
            return
        p = self._path(_s(att, "filename"), cwd)
        if p:
            note = "changed outside Claude (edited_text_file); state unknown"
            origin = self._origin(tp, line, sid, rec, None, cwd)
            evs.append(
                Ev(
                    "unknown",
                    p,
                    Source.BASH_UNTRACKED,
                    None,
                    ts,
                    origin,
                    soft=True,
                    note=note,
                    ots=ots,
                )
            )

    def _file_history(self, ctx: tuple[Any, ...], evs: list[Ev]) -> None:
        tp, line, sid, rec, cwd, ts, ots, _tidx = ctx
        snap = rec.get("snapshot")
        rts = ts or parse_ts(snap.get("timestamp") if isinstance(snap, dict) else None)
        origin = self._origin(tp, line, sid, rec, None, cwd)
        for key, b in filehistory.entries(rec):
            name = b.get("backupFileName")
            dk = (sid, key, repr(b.get("version")), repr(name))
            if dk in self.fh_seen:  # snapshots are cumulative: apply each backup once
                continue
            self.fh_seen.add(dk)
            p = filehistory.target(key, b, cwd)
            if p is None:
                self.stats.skipped["bad_path"] += 1
                continue
            bts = parse_ts(b.get("backupTime")) or rts
            o = bts or ots
            if name is None:
                note = "did not exist yet (file-history)"
                evs.append(
                    Ev("absent", p, Source.FILE_HISTORY, None, bts, origin, note=note, ots=o)
                )
                continue
            blob = filehistory.blob_path(self.claude_dir, sid, name)
            state = filehistory.blob_state(blob, self.fh_root)
            if state == "unsafe":
                self.stats.skipped["unsafe_blob"] += 1
                continue
            if state != "ok":
                self.missing_blobs.add((sid, str(name)))
                self.stats.skipped["missing_backup"] += 1
                continue
            evs.append(Ev("full", p, Source.FILE_HISTORY, (blob, None), bts, origin, ots=o))

    # --- tool calls -> events -------------------------------------------------------
    def _path(self, raw: str | None, cwd: str | None) -> str | None:
        if raw is None:
            return None
        p = canon(raw, cwd)
        if p is None:
            self.stats.skipped["bad_path"] += 1
        return p

    def _emit(
        self,
        evs: list[Ev],
        name: str,
        inp: dict[str, Any],
        cwd: str | None,
        block: dict[str, Any],
        tur: Any,
        origin: Origin,
        ts: datetime | None,
        ots: datetime | None,
        confirmed: bool,
    ) -> None:
        st = self.stats
        content = block.get("content")
        has_tur = tur is not _MISSING
        tur_d = tur if isinstance(tur, dict) else {}
        if name in FILE_TOOLS and confirmed:
            text = _text_of(content)
            if (
                block.get("is_error") is True
                or isinstance(tur, str)
                or text.startswith("<tool_use_error>")
                or (not has_tur and text.startswith("Error"))
            ):
                st.skipped["errored"] += 1
                return

        def ev(kind: str, path: str | None, source: Source, data: Any = None, **kw: Any) -> None:
            evs.append(Ev(kind, path, source, data, ts, origin, confirmed, ots=ots, **kw))
            if path and kind in ("full", "edit", "range") and _REWRITTEN.search(path):
                # bug 7: Claude Code itself may rewrite this file any time after this state
                evs.append(
                    Ev(
                        "unknown",
                        path,
                        source,
                        None,
                        ts,
                        origin,
                        confirmed,
                        ots=ots,
                        note=REWRITTEN,
                    )
                )

        def lossy_edit(source: Source) -> None:
            ev("unknown", p, source, note=LOSSY_EDIT)
            if base and base.startswith("\ufeff"):
                # bug 6: Read hides the BOM, so this transcript's earlier reads of the file
                # were UTF-16 (or BOM) bytes shown as plain text: not exact either.
                # shortcut: reads in other transcripts stay exact; upgrade if verify shows it.
                for e in evs:
                    if e.path == p and e.kind in ("full", "range") and e.source in _READS:
                        e.kind, e.data, e.note = "unknown", None, LOSSY_EDIT

        if name in ("Write", "Edit", "MultiEdit"):
            p = self._path(_s(tur_d, "filePath") or _s(inp, "file_path") or _s(inp, "path"), cwd)
            if p is None:
                if not (_s(tur_d, "filePath") or _s(inp, "file_path") or _s(inp, "path")):
                    st.unknown_shapes[f"{name}:no-path"] += 1
                return
            base = _s(tur_d, "originalFile")
            if name == "Write":
                body = _s(tur_d, "content")
                if body is None:
                    body = _s(inp, "content")
                if body is None:
                    body = _s(inp, "file_text")
                if body is None:
                    st.unknown_shapes["Write:no-content"] += 1
                    return
                if _lossy(base):  # item 18: bytes behind U+FFFD are gone, no exact original
                    base = None
                ev("full", p, Source.WRITE, (body, base))
                return
            hunks = tur_d.get("structuredPatch")
            hunks = hunks if isinstance(hunks, list) else None
            um = tur_d.get("userModified") is True
            if name == "Edit":
                old = _s(tur_d, "oldString")
                new = _s(tur_d, "newString")
                if old is None or new is None:
                    old, new = _s(inp, "old_string"), _s(inp, "new_string")
                if old is None or new is None:
                    st.unknown_shapes["Edit:shape"] += 1
                    return
                ra = tur_d.get("replaceAll", inp.get("replace_all")) is True
                if _lossy(base, old):  # bug 5: the bytes behind U+FFFD are gone
                    lossy_edit(Source.EDIT)
                    return
                ev("edit", p, Source.EDIT, (base, [(old, new, ra)], hunks, um))
                return
            edits = tur_d.get("edits") if isinstance(tur_d.get("edits"), list) else inp.get("edits")
            ops = []
            for e in edits if isinstance(edits, list) else []:
                o, n = _s(e, "old_string"), _s(e, "new_string")
                if o is None or n is None:
                    st.unknown_shapes["MultiEdit:shape"] += 1
                    return
                ops.append((o, n, e.get("replace_all") is True))
            base = base or _s(tur_d, "originalFileContents")
            if _lossy(base, *(o for o, _, _ in ops)):
                lossy_edit(Source.MULTI_EDIT)
                return
            ev("edit", p, Source.MULTI_EDIT, (base, ops, hunks, um))
        elif name == "NotebookEdit":
            p = self._path(_s(inp, "notebook_path") or _s(inp, "file_path"), cwd)
            if p:
                ev(
                    "unknown",
                    p,
                    Source.NOTEBOOK_EDIT,
                    note="NotebookEdit is not replayed (shape unverified); state unknown",
                )
        elif name == "Read":
            self._read(ev, inp, cwd, content, tur, has_tur)
        elif name == "Bash":
            self._bash(evs, ev, inp, cwd, block, tur, confirmed)

    def _read(
        self, ev: Any, inp: dict[str, Any], cwd: str | None, content: Any, tur: Any, has_tur: bool
    ) -> None:
        st = self.stats
        f = tur.get("file") if isinstance(tur, dict) else None
        p = self._path(
            (_s(f, "filePath") if isinstance(f, dict) else None) or _s(inp, "file_path"), cwd
        )
        if p is None:
            return
        if isinstance(tur, dict):
            typ = tur.get("type")
            if typ == "image" or _has_image(content):
                ev("binary", p, Source.READ, note="binary (image) read; not rebuildable")
                return
            if typ != "text" or not isinstance(f, dict) or not isinstance(f.get("content"), str):
                st.unknown_shapes[f"Read:{typ}"] += 1
                return
            body: str = f["content"]
            # SE#3/RT-30: Claude Code shows non-UTF-8 bytes as U+FFFD; real bytes unknown.
            # shortcut: a valid UTF-8 file that really contains U+FFFD is downgraded too (safe:
            # unknown, never a wrong exact); revisit if users report it.
            if "\ufffd" in body:
                ev("unknown", p, Source.READ, note=LOSSY_READ)
                return
            start, num, total = f.get("startLine"), f.get("numLines"), f.get("totalLines")
            capped = tur.get("truncatedByTokenCap") or f.get("truncatedByTokenCap")
            if start == 1 and num == total and isinstance(num, int) and not capped:
                ev("full", p, Source.READ, (body, None))
            elif isinstance(start, int) and start >= 1:
                total = total if isinstance(total, int) else None
                ev("range", p, Source.READ_PARTIAL, (start, body.split("\n"), total))
            return
        if has_tur:
            return
        if _has_image(content):
            ev("binary", p, Source.READ, note="binary (image) read; not rebuildable")
            return
        got = strip_read_prefixes(_text_of(content))
        if got is None:
            st.skipped["read_unparsed"] += 1
            return
        first, lines = got
        # R5: the Read tool cuts lines at its per-line cap, so a line that long may be cut short.
        # shortcut: the cut marker is unverified on real logs; any line >= the cap is distrusted.
        if any(len(x) >= READ_LINE_CAP or x.endswith(_CUT_MARKS) for x in lines):
            st.skipped["read_truncated"] += 1
            return
        if any("\ufffd" in x for x in lines):  # lossy text, as above
            ev("unknown", p, Source.READ, note=LOSSY_READ)
            return
        ranged = "offset" in inp or "limit" in inp
        if first == 1 and not ranged and len(lines) < 2000:
            ev("full", p, Source.READ, ("\n".join(lines), None))
        else:
            ev("range", p, Source.READ_PARTIAL, (first, lines, None))

    def _bash(
        self,
        evs: list[Ev],
        ev: Any,
        inp: dict[str, Any],
        cwd: str | None,
        block: dict[str, Any],
        tur: Any,
        confirmed: bool,
    ) -> None:
        cmd = _s(inp, "command")
        if cmd is None:
            return
        tur_d = tur if isinstance(tur, dict) else {}
        failed = block.get("is_error") is True or isinstance(tur, str) or tur_d.get("interrupted")
        warn: tuple[str, ...] = ("applied asynchronously",) if inp.get("run_in_background") else ()
        if failed:
            warn += ("command failed or was interrupted; effects uncertain",)
        kw = {"command": cmd, "warnings": warn}
        diffed: set[str] = set()
        bed = tur_d.get("bashEditDiff")
        files = bed.get("files") if isinstance(bed, dict) else None
        for f in files if isinstance(files, list) else []:
            p = self._path(_s(f, "filePath"), cwd)
            if p and isinstance(f.get("hunks"), list):
                diffed.add(p)
                ev("hunks", p, Source.BASH_EDIT_DIFF, f["hunks"], **kw)
        parsed = bash.parse(cmd, cwd)
        if parsed.unparsed:
            self.stats.skipped["bash_unparsed"] += parsed.unparsed
        # A no-op pull/stash says so; skip its repo-wide taint only when every such git command
        # in this Bash call printed the marker (the output of several is mixed together).
        out = tur_d.get("stdout")
        out = out if isinstance(out, str) else ""
        noop = set()
        for sub, marks in _NOOP_GIT.items():
            n = sum(1 for op in parsed.ops if op[0] == "tree" and op[2] == sub)
            if n and sum(out.count(m) for m in marks) >= n:
                noop.add(sub)
        for op in parsed.ops:
            k = op[0]
            if k == "rm":
                ev("rm_tree", op[1], Source.BASH_RM, op[2], **kw)
            elif k == "rmglob":
                ev("rmglob", op[1], Source.BASH_RM, op[2], **kw)
            elif k in ("mv", "cp"):
                src = Source.BASH_MV if k == "mv" else Source.BASH_CP
                ev(k, None, src, op[1:], **kw)
            elif k == "heredoc":
                _, p, body, quoted = op
                if quoted and not failed and confirmed:
                    ev("full", p, Source.BASH_HEREDOC, (body, None), **kw)
                else:
                    note = "written by Bash heredoc with unknown content; state unknown"
                    ev("unknown", p, Source.BASH_UNTRACKED, note=note, **kw)
            elif k == "tree" and op[2] not in noop:
                note = "repo-wide git command may have changed it; state unknown"
                ev("unknown_tree", op[1], Source.BASH_UNTRACKED, note=note, **kw)
            elif k == "untrackedtree" and op[1] not in diffed:
                note = "may have been changed by Bash; state unknown"
                ev("unknown_tree", op[1], Source.BASH_UNTRACKED, note=note, **kw)
            elif k == "script" and op[2] not in diffed:
                name = op[1].rsplit("/", 1)[-1] if op[1] else "a script"
                note = f"may have been changed by script {name}; state unknown"
                # run from the home folder: only files directly in it, not every project below
                shallow = op[2] == self.home
                ev("script", op[2], Source.BASH_UNTRACKED, (op[1], shallow), note=note, **kw)
            elif k == "anywhere":
                note = (
                    "may have been changed by Bash in a folder unrm could not follow; state unknown"
                )
                ev("unknown_anywhere", None, Source.BASH_UNTRACKED, (op[1], op[2]), note=note, **kw)
            elif k == "untrackedglob":
                note = "may have been changed by Bash; state unknown"
                ev("unknown_glob", op[1], Source.BASH_UNTRACKED, op[2], note=note, **kw)
            elif k == "untracked" and op[1] not in diffed:
                note = "may have been changed by Bash; state unknown"
                ev("unknown", op[1], Source.BASH_UNTRACKED, soft=op[2], note=note, **kw)
        hint = tur_d.get("staleReadFileStateHint")
        if hint is not None:
            for raw in set(_HINT_PATH.findall(orjson.dumps(hint).decode())):
                p = canon(raw, cwd)
                if p:
                    note = "changed outside Claude (stale read hint); state unknown"
                    ev("unknown", p, Source.BASH_UNTRACKED, soft=True, note=note, **kw)


_READS = (Source.READ, Source.READ_PARTIAL)


def _lossy(*texts: str | None) -> bool:
    """Text Claude Code showed with U+FFFD (decoded lossily, not UTF-8) or starting with U+FEFF (a
    byte-order mark: UTF-16 logs as decoded text, so the bytes can't be rebuilt). shortcut: a
    real UTF-8 file with U+FFFD or a BOM is downgraded too (the safe direction)."""
    return any(t is not None and ("\ufffd" in t or t.startswith("\ufeff")) for t in texts)
