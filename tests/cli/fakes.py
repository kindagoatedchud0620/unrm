"""Fake engine: builds api.Index objects directly, so CLI tests don't need the real scanner."""

from __future__ import annotations

import difflib
import hashlib
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from unrm.engine import api
from unrm.engine.api import (
    DiskStatus,
    DoctorReport,
    FileRecord,
    Filter,
    Index,
    Quality,
    ScanStats,
    Source,
    VerifyItem,
    VerifyReport,
    Version,
)

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def ver(
    path: str,
    content: bytes | None = b"hello\n",
    *,
    quality: Quality = Quality.EXACT,
    source: Source = Source.WRITE,
    minutes: int = 0,
    session: str = "abcdef12-0000",
    known_lines: tuple[tuple[int, int], ...] = (),
    command: str | None = None,
) -> Version:
    origin = api.Origin(Path("/fake/t.jsonl"), 1, session, None, None, False, "2.0.0", "/")
    return Version(
        path=path,
        ts=T0 + timedelta(minutes=minutes),
        source=source,
        quality=quality,
        content=content,
        size=None if content is None else len(content),
        sha256=None if content is None else hashlib.sha256(content).hexdigest(),
        known_lines=known_lines,
        origin=origin,
        command=command,
    )


def record(path: str, versions: list[Version], disk: DiskStatus = DiskStatus.MISSING) -> FileRecord:
    good = [v for v in versions if v.quality in (Quality.EXACT, Quality.PARTIAL) and v.confirmed]
    exact = [v for v in good if v.quality == Quality.EXACT]
    best = (exact or good or [None])[-1]
    removed = next((v for v in reversed(versions) if v.source == Source.BASH_RM), None)
    ts = [v.ts for v in versions if v.ts]
    sessions = sorted({v.origin.session_id for v in versions if v.origin})
    return FileRecord(path, versions, disk, best, max(ts) if ts else None, sessions, removed)


def sample_index(claude_dir: Path) -> Index:
    """A small mixed index: missing exact, removed-by-rm, on-disk match, partial, unknown."""
    gone = "/proj/src/gone.py"
    rmd = "/proj/src/removed.txt"
    files = [
        record(gone, [ver(gone, b"v1\n"), ver(gone, b"v2\n", source=Source.EDIT, minutes=5)]),
        record(
            rmd,
            [
                ver(rmd, b"data\n", minutes=1),
                ver(
                    rmd,
                    None,
                    quality=Quality.ABSENT,
                    source=Source.BASH_RM,
                    minutes=2,
                    command="rm -rf src/",
                ),
            ],
        ),
        record("/proj/README.md", [ver("/proj/README.md", b"# hi\n")], DiskStatus.MATCH),
        record(
            "/proj/big.txt",
            [
                ver(
                    "/proj/big.txt",
                    b"one\nthree\n",
                    quality=Quality.PARTIAL,
                    source=Source.READ_PARTIAL,
                    known_lines=((1, 1), (3, 3)),
                )
            ],
        ),
        record(
            "/proj/odd.sh",
            [ver("/proj/odd.sh", None, quality=Quality.UNKNOWN, source=Source.BASH_UNTRACKED)],
            DiskStatus.CHANGED,
        ),
    ]
    stats = ScanStats(claude_dir=claude_dir, transcripts=1, sessions=1, lines=10, parsed=9)
    stats.skipped["bash_unparsed"] = 2
    return Index({f.path: f for f in files}, stats)


class FakeEngine:
    def __init__(self, index: Index) -> None:
        self.index = index
        self.content_calls = 0

    def scan(self, claude_dir: Path, flt: Filter | None = None, progress=None) -> Index:
        files = dict(self.index.files)
        if flt and flt.project:
            pre = str(flt.project).rstrip("/") + "/"
            files = {k: f for k, f in files.items() if k.startswith(pre)}
        if flt and flt.since:
            since = flt.since
            files = {k: f for k, f in files.items() if f.last_touched and f.last_touched >= since}
        return Index(files, replace(self.index.stats, claude_dir=claude_dir))

    def content(self, rec: FileRecord, v: Version) -> bytes | None:
        self.content_calls += 1
        return v.content

    def version_at(self, rec: FileRecord, at: datetime | None = None) -> Version | None:
        vs = [v for v in rec.versions if at is None or (v.ts and v.ts <= at)]
        good = [v for v in vs if v.confirmed and v.quality in (Quality.EXACT, Quality.PARTIAL)]
        exact = [v for v in good if v.quality == Quality.EXACT]
        return (exact or good or [None])[-1]

    def unified_diff(self, a: Version | None, b: Version, context: int = 3) -> str:
        old = (a.content or b"").decode() if a else ""
        new = (b.content or b"").decode()
        lines = difflib.unified_diff(old.splitlines(True), new.splitlines(True), n=context)
        return "".join(lines)

    def verify(self, index: Index) -> VerifyReport:
        return VerifyReport(
            checked=2,
            exact=1,
            skipped=Counter({"changed by Bash": 1}),
            items=[
                VerifyItem("/proj/README.md", True, None),
                VerifyItem("/proj/x.py", False, "length 9 vs 8; first diff at byte 3 (line 1)"),
            ],
            by_source={"Write": (1, 2)},
        )

    def doctor(self, claude_dir: Path) -> DoctorReport:
        return DoctorReport(
            claude_dir=claude_dir,
            projects_dir_exists=True,
            file_history_exists=False,
            sessions=1,
            transcripts=1,
            oldest=T0,
            newest=T0,
            cc_versions=Counter({"2.0.0": 1}),
            cleanup_period_days=None,
            cleanup_is_default=True,
            file_history_missing_backups=0,
            warnings=["logs older than 30 days are deleted by Claude Code"],
        )

    def install(self, mp: pytest.MonkeyPatch) -> FakeEngine:
        for name in ("scan", "content", "version_at", "unified_diff", "verify", "doctor"):
            mp.setattr(api, name, getattr(self, name))
        return self
