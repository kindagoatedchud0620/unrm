from __future__ import annotations

import builtins
import io
import json
import os
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.build import build
from unrm.engine import api

WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def snapshot(root: Path) -> dict[str, tuple[bytes, int]]:
    return {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("name", ["file_history", "bash_mv", "subagent_layouts", "huge_file"])
def test_scan_is_read_only(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = build(name, tmp_path / name)
    (t.claude / "settings.json").write_text('{"cleanupPeriodDays": 14}')
    claude = str(t.claude.resolve())
    before = snapshot(t.claude)
    real_open, real_os_open = builtins.open, os.open

    def under_claude(file: Any) -> bool:
        if isinstance(file, int):
            return False
        return os.path.realpath(os.fsdecode(file)).startswith(claude)

    def guard_open(file: Any, mode: str = "r", *a: Any, **k: Any) -> Any:
        if under_claude(file) and any(c in mode for c in "wax+"):
            raise AssertionError(f"write-mode open under claude dir: {mode}")
        return real_open(file, mode, *a, **k)

    def guard_os_open(path: Any, flags: int, *a: Any, **k: Any) -> int:
        if under_claude(path) and flags & WRITE_FLAGS:
            raise AssertionError("write-mode os.open under claude dir")
        return real_os_open(path, flags, *a, **k)

    monkeypatch.setattr(builtins, "open", guard_open)
    monkeypatch.setattr(io, "open", guard_open)
    monkeypatch.setattr(os, "open", guard_os_open)
    idx = api.scan(t.claude)
    for rec in idx.files.values():
        for v in rec.versions:
            api.content(rec, v)
    api.verify(idx)
    api.doctor(t.claude)
    monkeypatch.undo()
    assert snapshot(t.claude) == before


def test_verify_by_source_and_redacted_reasons(tmp_path: Path) -> None:
    t = build("write_update", tmp_path / "w")
    secret = "v = 2  # secret\n"
    idx = api.scan(t.claude)
    rep = api.verify(idx)
    assert rep.checked == 1 and rep.exact == 1 and rep.percent == 100.0
    assert rep.by_source == {"Write": (1, 1)}
    (t.disk / "proj" / "a.py").write_text(secret)
    rep = api.verify(api.scan(t.claude))
    assert rep.exact == 0 and rep.checked == 1
    reason = rep.items[0].reason or ""
    assert "byte 5" in reason and "line 1" in reason and "secret" not in reason


def test_doctor(tmp_path: Path) -> None:
    t = build("file_history", tmp_path / "fh")
    rep = api.doctor(t.claude)
    assert rep.projects_dir_exists and rep.file_history_exists
    assert rep.sessions == 1 and rep.transcripts == 1
    assert rep.cleanup_period_days is None and rep.cleanup_is_default
    assert rep.file_history_missing_backups == 1
    assert rep.oldest and rep.newest and not rep.cc_versions  # snapshots carry no version
    (t.claude / "settings.json").write_text(json.dumps({"cleanupPeriodDays": 7}))
    rep = api.doctor(t.claude)
    assert rep.cleanup_period_days == 7 and not rep.cleanup_is_default


def test_stats_and_filters(tmp_path: Path) -> None:
    t = build("unknown_record_type", tmp_path / "u")
    st = api.scan(t.claude).stats
    assert st.unknown_shapes["mystery-record"] == 1
    assert st.transcripts == 1 and st.parsed > 0 and st.seconds > 0
    assert st.cc_versions["2.1.337"] > 0
    t = build("garbled_line", tmp_path / "g")
    idx = api.scan(t.claude)
    assert idx.stats.garbled >= 1
    first = min(v.ts for r in idx.files.values() for v in r.versions if v.ts)
    assert len(api.scan(t.claude, api.Filter(before=first)).files) == 1
    assert api.scan(t.claude, api.Filter(project=tmp_path / "elsewhere")).files == {}
    calls: list[tuple[int, int]] = []
    api.scan(t.claude, progress=lambda a, b: calls.append((a, b)))
    assert calls == [(1, 1)]


def test_version_at_and_diff(tmp_path: Path) -> None:
    t = build("edit_chain_no_original", tmp_path / "e")
    rec = next(iter(api.scan(t.claude).files.values()))
    first, last = rec.versions[0], rec.versions[-1]
    assert api.version_at(rec) is rec.best
    assert first.ts is not None and api.version_at(rec, first.ts) is first
    d = api.unified_diff(first, last)
    assert "-a = 1" in d and "+a = 10" in d and "+b = 20" in d
    assert api.unified_diff(None, first).count("+") >= 2
