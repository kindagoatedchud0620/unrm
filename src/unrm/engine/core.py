"""Glue implementing engine/api.py: scan, content, version_at, unified_diff, verify, doctor."""

from __future__ import annotations

import difflib
import hashlib
import heapq
import os
import stat
import time
from collections import Counter
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

import orjson

from unrm.engine import discover
from unrm.engine.api import (
    DiskStatus,
    DoctorReport,
    FileRecord,
    Filter,
    Index,
    Progress,
    Quality,
    ScanStats,
    Source,
    VerifyItem,
    VerifyReport,
    Version,
)
from unrm.engine.paths import canon, group_key, is_windows, under
from unrm.engine.records import Scanner
from unrm.engine.replay import UNKNOWN, PathLog, advance, run, state_bytes

DISK_CAP = 50 * 1024 * 1024
_MIN = datetime.min.replace(tzinfo=timezone.utc)
_QUALITY = {"E": Quality.EXACT, "P": Quality.PARTIAL, "U": Quality.UNKNOWN, "A": Quality.ABSENT}
_REMOVERS = (Source.BASH_RM, Source.BASH_MV)


_O_READ = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)


def _regular_size(path: str) -> int | None:
    """Size of a regular file (symlinks followed), else None. stat never blocks on a FIFO."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return st.st_size if stat.S_ISREG(st.st_mode) else None


def _read_disk(path: str, size: int | None = None) -> bytes | None:
    """Bytes of a regular file on disk (read-only, capped), or None if unreadable, too large or
    not a regular file. FIFOs, sockets, devices and dirs are never opened, so this can't block."""
    if size is None:
        size = _regular_size(path)
    if size is None or size > DISK_CAP:
        return None
    try:
        fd = os.open(path, _O_READ)
    except (OSError, ValueError):
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):  # swapped since the stat
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            return f.read(DISK_CAP + 1)
    except OSError:
        return None
    finally:
        os.close(fd)


def _disk_equals(path: str, want: bytes | None) -> bool:
    """Is the file on disk byte-equal to want? Compares the size first; reads only on a tie."""
    if want is None:
        return False
    size = _regular_size(path)
    return size == len(want) and _read_disk(path, size) == want


def _on_disk(path: str) -> bool:
    if is_windows(path) and os.name != "nt":
        return False
    try:
        return os.path.lexists(path)
    except (OSError, ValueError):
        return False


def _record(log: PathLog) -> FileRecord:
    drafts = log.drafts
    best_i = None
    for want in ("E", "P"):
        for i in range(len(drafts) - 1, -1, -1):
            if drafts[i].state[0] == want and drafts[i].ev.confirmed:
                best_i = i
                break
        if best_i is not None:
            break
    versions: list[Version] = []
    removed_by: Version | None = None
    moved_to: str | None = None
    sessions: list[str] = []
    binary = False
    for i, d in enumerate(drafts):
        ev = d.ev
        v = Version(
            path=log.display,
            ts=ev.ts,
            source=d.source,
            quality=_QUALITY[d.state[0]],
            content=state_bytes(d.state) if i == best_i else None,
            size=d.size,
            sha256=d.sha256,
            confirmed=ev.confirmed,
            known_lines=d.known,
            origin=ev.origin,
            command=ev.command,
            note=d.note,
            warnings=d.warnings,
        )
        versions.append(v)
        if d.source in _REMOVERS and d.state[0] == "A":
            removed_by, moved_to = v, d.moved_to
        elif d.state[0] in ("E", "P"):
            removed_by = moved_to = None
        binary |= ev.kind == "binary"
        if ev.origin and ev.origin.session_id not in sessions:
            sessions.append(ev.origin.session_id)
    best = versions[best_i] if best_i is not None else None
    stale_by = None
    if best_i is not None:  # removals (ABSENT) after best are not staleness; unknown writes are
        stale_by = next((v for v in versions[best_i + 1 :] if v.quality is Quality.UNKNOWN), None)
    stamps = [v.ts for v in versions if v.ts is not None]
    rec = FileRecord(
        path=log.display,
        versions=versions,
        disk=_disk(log.display, best),
        best=best,
        last_touched=max(stamps) if stamps else None,
        sessions=sessions,
        removed_by=removed_by,
        moved_to=moved_to,
        binary=binary and best is None,
        stale_by=stale_by,
    )
    rec._unrm_evs = log.evs  # type: ignore[attr-defined]  # for re-materializing content
    for v in versions:
        object.__setattr__(v, "_unrm_rec", rec)
    return rec


def _last_confirmed(versions: list[Version]) -> Version | None:
    return next((v for v in reversed(versions) if v.confirmed), None)


def _disk(path: str, best: Version | None) -> DiskStatus:
    if not _on_disk(path):
        return DiskStatus.MISSING
    # later unknown/removed/partial events don't matter: the bytes on disk equal best
    # (staleness is shown separately from stale_by)
    if best is not None and best.quality is Quality.EXACT and _disk_equals(path, best.content):
        return DiskStatus.MATCH
    return DiskStatus.CHANGED


def scan(claude_dir: Path, flt: Filter | None = None, progress: Progress | None = None) -> Index:
    t0 = time.perf_counter()
    claude_dir = Path(claude_dir)
    flt = flt or Filter()
    stats = ScanStats(claude_dir=claude_dir)
    found = discover.transcripts(claude_dir)
    stats.transcripts = len(found)
    stats.sessions = len({sid for _, sid in found})
    sc = Scanner(claude_dir, stats)
    for i, (path, sid) in enumerate(found):
        try:
            sc.scan_file(path, sid, None if progress is None else partial(progress, i, len(found)))
        except OSError:
            stats.skipped["unreadable_transcript"] += 1
        if progress is not None:
            progress(i + 1, len(found))
    per = sc.finish()
    if flt.before is not None:
        cut = flt.before
        per = [[e for e in evs if e.ots is None or e.ots <= cut] for evs in per]
    merged = heapq.merge(*per, key=lambda e: e.ots or _MIN)  # R6: line order within a file
    logs = run(merged)
    proj = canon(str(Path(flt.project).expanduser().absolute())) if flt.project else None
    pk = group_key(proj) if proj else None
    files: dict[str, FileRecord] = {}
    for gk, log in logs.items():
        if pk is not None and gk != pk and not under(gk, pk):
            continue
        if all(e.kind == "absent" for e in log.evs):  # FT#9: only "did not exist yet" rows
            continue
        if progress is not None:  # item 14: a raise here cancels between files
            progress(len(found), len(found))
        rec = _record(log)
        if flt.since is not None and (rec.last_touched is None or rec.last_touched < flt.since):
            continue
        files[rec.path] = rec
    stats.seconds = time.perf_counter() - t0
    return Index(files=files, stats=stats)


_EVERY = 64  # the fewest events between replay checkpoints


def _replay_to(rec: FileRecord, i: int) -> bytes | None:
    """Bytes of draft i, replayed with the scan's own rules from the cursor or a checkpoint."""
    evs = getattr(rec, "_unrm_evs", [])
    cur = getattr(rec, "_unrm_cursor", None)
    # (events consumed, index of the first draft the last event emitted, those drafts, scratch log)
    # a checkpoint is (events consumed, first draft index, those drafts, log state, log bases copy)
    cps = getattr(rec, "_unrm_cps", None)
    if cps is None and cur is not None and i < cur[1]:
        # checkpoints start on the first step back, so forward-only callers keep no extra texts
        cps = rec._unrm_cps = []  # type: ignore[attr-defined]
    cp = next((c for c in reversed(cps or []) if c[1] <= i), None)
    if cur is not None and cur[1] <= i and (cp is None or cp[1] <= cur[1]):
        k, base, drafts, log = cur
    else:
        k, base, drafts, state, bases = cp or (0, 0, [], UNKNOWN, {})
        log = PathLog(rec.path, state=state, bases={t: set(p) for t, p in bases.items()})
    every = max(_EVERY, len(evs) // 16)  # at most ~16 checkpoints, each keeps one file text alive
    while i >= base + len(drafts) and k < len(evs):
        base += len(drafts)
        drafts = advance(log, evs[k])
        k += 1
        if cps is not None and k == (len(cps) + 1) * every:
            cps.append((k, base, drafts, log.state, {t: set(p) for t, p in log.bases.items()}))
    rec._unrm_cursor = (k, base, drafts, log)  # type: ignore[attr-defined]
    return state_bytes(drafts[i - base].state) if base <= i < base + len(drafts) else None


def content(rec: FileRecord, v: Version) -> bytes | None:
    if v.content is not None:
        return v.content
    if v.quality not in (Quality.EXACT, Quality.PARTIAL):
        return None
    i = next((n for n, x in enumerate(rec.versions) if x is v), None)
    data = None if i is None else _replay_to(rec, i)
    # replay re-reads file-history blobs from disk, so bytes that differ from scan time (a changed
    # or deleted blob, or any draft misalignment) must never be returned as this version
    ok = data is not None and v.sha256 is not None and hashlib.sha256(data).hexdigest() == v.sha256
    return data if ok else None


def _bytes_of(v: Version) -> bytes | None:
    if v.content is not None:
        return v.content
    rec = getattr(v, "_unrm_rec", None)
    return content(rec, v) if rec is not None else None


def version_at(rec: FileRecord, at: datetime | None = None) -> Version | None:
    exact = partial = None
    for v in rec.versions:
        if at is not None and v.ts is not None and v.ts > at:
            break
        if not v.confirmed:
            continue
        if v.quality is Quality.EXACT:
            exact = v
        elif v.quality is Quality.PARTIAL:
            partial = v
    return exact or partial


def unified_diff(a: Version | None, b: Version, context: int = 3) -> str:
    def label(v: Version) -> str:
        return f"{v.path} ({v.source.value}, {v.ts.isoformat() if v.ts else 'no time'})"

    if b.quality not in (Quality.EXACT, Quality.PARTIAL):
        return f"({b.quality.value}: no content to diff)\n"
    old = b"" if a is None else _bytes_of(a)  # older first: content()'s cursor only moves forward
    new = _bytes_of(b)
    if new is None or old is None:
        return "(content not available)\n"
    if b"\x00" in new or b"\x00" in old:
        return "(binary content differs)\n" if new != old else ""
    lines = difflib.unified_diff(
        old.decode("utf-8", "replace").splitlines(keepends=True),
        new.decode("utf-8", "replace").splitlines(keepends=True),
        fromfile=label(a) if a else "/dev/null",
        tofile=label(b),
        n=context,
    )
    return "".join(x if x.endswith("\n") else x + "\n\\ No newline at end of file\n" for x in lines)


def _diff_reason(want: bytes, got: bytes) -> str:
    """Redacted mismatch reason: lengths, offset and line number only, never content."""
    n = next(
        (i for i, (x, y) in enumerate(zip(want, got, strict=False)) if x != y),
        min(len(want), len(got)),
    )
    line = want[:n].count(b"\n") + 1
    if got == want.replace(b"\n", b"\r\n"):  # bug 6: Claude Code logs CRLF files with LF
        return f"line endings only: CRLF on disk, logs keep LF ({len(want)} vs {len(got)} bytes)"
    return f"length {len(want)} vs {len(got)} on disk; first diff at byte {n} (line {line})"


def verify(index: Index) -> VerifyReport:
    checked = exact = stale_match = 0
    skipped: Counter[str] = Counter()
    items: list[VerifyItem] = []
    per: dict[str, list[int]] = {}
    activity = _activity(index)
    for path, rec in sorted(index.files.items()):
        if rec.disk is DiskStatus.MISSING:
            skipped["missing on disk"] += 1
            continue
        last = _last_confirmed(rec.versions)
        if rec.binary:
            skipped["binary"] += 1
            continue
        if last is None or last.quality is not Quality.EXACT:
            stale_match += (
                rec.disk is DiskStatus.MATCH
            )  # same test as list: match == exact + stale_match
            skipped[f"newest is {last.quality.value if last else 'unconfirmed'}"] += 1
            continue
        want = _bytes_of(last)
        got = _read_disk(path)
        if want is None or got is None:
            skipped["unreadable or too large"] += 1
            continue
        ok = want == got
        if not ok and _changed_after_logs(path, activity):
            skipped["changed after the logs"] += 1
            continue
        checked += 1
        exact += ok
        tally = per.setdefault(last.source.value, [0, 0])
        tally[0] += ok
        tally[1] += 1
        items.append(VerifyItem(path, ok, None if ok else _diff_reason(want, got)))
    by_source = {k: (v[0], v[1]) for k, v in per.items()}
    return VerifyReport(checked, exact, skipped, items, by_source, stale_match)


QUIET = 120  # seconds: logged activity this close to a change means Claude may have made it


def _activity(index: Index) -> dict[str, list[float]]:
    """Folder -> sorted times of every logged version of a file in it."""
    out: dict[str, list[float]] = {}
    for path, rec in index.files.items():
        times = out.setdefault(path.rsplit("/", 1)[0], [])
        times += [v.ts.timestamp() for v in rec.versions if v.ts]
    for times in out.values():
        times.sort()
    return out


def _changed_after_logs(path: str, activity: dict[str, list[float]]) -> bool:
    """The file changed on disk after all logged activity in its folder: an edit outside Claude
    (or in a session whose logs are gone), not a miss. A change while Claude was still working
    in the folder may be a write unrm failed to see, so it stays a miss."""
    try:
        mtime = os.stat(path).st_mtime
    except OSError:
        return False
    times = activity.get(path.rsplit("/", 1)[0], [])
    return bool(times) and mtime > times[-1] + QUIET


def doctor(claude_dir: Path, index: Index | None = None) -> DoctorReport:
    """index: reuse a scan the caller already has (private; api.doctor always scans)."""
    claude_dir = Path(claude_dir)
    warnings: list[str] = []
    days: int | None = None
    settings = claude_dir / "settings.json"
    try:
        with open(settings, "rb") as f:
            raw = orjson.loads(f.read()).get("cleanupPeriodDays")
        if isinstance(raw, int) and not isinstance(raw, bool):
            days = raw
    except FileNotFoundError:
        pass
    except (OSError, orjson.JSONDecodeError, AttributeError):
        warnings.append("settings.json could not be read")
    projects = (claude_dir / "projects").is_dir()
    history = (claude_dir / "file-history").is_dir()
    if not projects:
        warnings.append("no projects/ folder: nothing to scan")
    idx = index if index is not None else scan(claude_dir)
    st = idx.stats
    keep = days if days is not None else 30
    if st.oldest is not None:
        age = (datetime.now(timezone.utc) - st.oldest).days
        if age >= keep - 3:
            warnings.append(
                f"oldest log is {age} days old; Claude Code prunes logs after ~{keep} days"
                + (
                    ""
                    if days is not None
                    else " (cleanupPeriodDays unset; Claude Code default is 30)"
                )
            )
    if st.garbled:
        warnings.append(f"{st.garbled} transcript lines could not be decoded")
    if st.unknown_shapes:
        warnings.append(f"{sum(st.unknown_shapes.values())} records with unknown shapes")
    missing = st.skipped.get("missing_backup", 0)
    if missing:
        warnings.append(f"{missing} file-history backups referenced but missing")
    return DoctorReport(
        claude_dir=claude_dir,
        projects_dir_exists=projects,
        file_history_exists=history,
        sessions=st.sessions,
        transcripts=st.transcripts,
        oldest=st.oldest,
        newest=st.newest,
        cc_versions=st.cc_versions,
        cleanup_period_days=days,
        cleanup_is_default=days is None,
        file_history_missing_backups=missing,
        warnings=warnings,
    )
