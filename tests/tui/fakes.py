"""Hand-built Index objects and fake safety/engine functions for TUI tests. No real logs."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from unrm.cli import safety
from unrm.engine.api import (
    DiskStatus,
    FileRecord,
    Index,
    Origin,
    Quality,
    ScanStats,
    Source,
    Version,
)


def ts(day: int) -> datetime:
    return datetime(2026, 1, day, 12, 0, tzinfo=timezone.utc)


def version(path: str, day: int, text: str, *, confirmed: bool = True, note: str | None = None):
    origin = Origin(
        Path("/fake/t.jsonl"), day, f"sess{day:04d}abcdef", None, None, False, None, None
    )
    return Version(
        path=path,
        ts=ts(day),
        source=Source.WRITE,
        quality=Quality.EXACT,
        content=text.encode(),
        confirmed=confirmed,
        origin=origin,
        note=note,
    )


def record(path: str, disk: DiskStatus, day: int) -> FileRecord:
    v1 = version(path, day, "one\ntwo\n")
    v2 = version(path, day + 1, "one\nTWO\n")
    v3 = version(path, day + 2, "never ran\n", confirmed=False, note="no result")
    return FileRecord(
        path=path,
        versions=[v1, v2, v3],
        disk=disk,
        best=v2,
        last_touched=ts(day + 2),
        sessions=[v1.origin.session_id],  # type: ignore[union-attr]
    )


def make_index() -> Index:
    recs = [
        record("/proj/src/app.py", DiskStatus.MATCH, 1),
        record("/proj/src/gone.py", DiskStatus.MISSING, 2),
        record("/proj/README.md", DiskStatus.CHANGED, 3),
        record("/proj/docs/Notes.txt", DiskStatus.MISSING, 4),
    ]
    return Index(files={r.path: r for r in recs}, stats=ScanStats(claude_dir=Path("/fake")))


def fake_diff(a: Version | None, b: Version, context: int = 3) -> str:
    old = (a.content or b"").decode().splitlines()[-1] if a else ""
    new = (b.content or b"").decode().splitlines()[-1]
    return f"--- a\n+++ b\n@@ -1 +1 @@\n-{old}\n+{new}\n"


class FakeSafety:
    """Records calls to plan_restore/apply_plan."""

    def __init__(self) -> None:
        self.planned: list[list[Version]] = []
        self.plan_kwargs: list[dict] = []
        self.applied: list[safety.RestorePlan] = []

    def plan_restore(self, versions, **kw) -> safety.RestorePlan:
        self.planned.append(list(versions))
        self.plan_kwargs.append(kw)
        root = Path("/tmp/unrm-restored/X")
        items = [
            safety.PlannedWrite(v, root / v.path.lstrip("/"), safety.Action.CREATE, False)
            for v in versions
        ]
        return safety.RestorePlan(root=root, in_place=False, items=items)

    def apply_plan(self, plan, *, confirm):
        self.applied.append(plan)
        assert confirm(plan.items[0]) is False
        out = list(plan.items)
        out[-1] = safety.PlannedWrite(**{**out[-1].__dict__, "error": "disk full"})
        return out
