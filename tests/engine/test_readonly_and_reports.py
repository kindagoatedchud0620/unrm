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
    a = t.disk / "proj" / "a.py"
    a.write_text(secret)
    idx = api.scan(t.claude)
    when = max(v.ts for r in idx.files.values() for v in r.versions if v.ts).timestamp()
    os.utime(a, (when, when))  # changed while Claude was working here: a real miss
    rep = api.verify(api.scan(t.claude))
    assert rep.exact == 0 and rep.checked == 1
    reason = rep.items[0].reason or ""
    assert "byte 5" in reason and "line 1" in reason and "secret" not in reason


def test_verify_sets_aside_files_changed_after_the_logs(tmp_path: Path) -> None:
    # bug 7: a file edited days after any logged activity in its folder was changed outside
    # Claude; it says nothing about unrm's accuracy, so verify counts it apart, not as a miss
    t = build("write_update", tmp_path / "w")
    (t.disk / "proj" / "a.py").write_text("edited by hand later\n")  # mtime: now, weeks later
    rep = api.verify(api.scan(t.claude))
    assert rep.checked == 0 and rep.exact == 0
    assert rep.skipped["changed after the logs"] == 1


def test_verify_names_line_ending_only_mismatches(tmp_path: Path) -> None:
    # bug 6: Claude Code logs CRLF files with LF; say so instead of a bare byte offset
    t = build("write_update", tmp_path / "w")
    idx = api.scan(t.claude)
    rec = next(r for r in idx.files.values() if r.path.endswith("/proj/a.py"))
    want = api.content(rec, rec.best)
    assert want is not None and b"\n" in want
    f = t.disk / "proj" / "a.py"
    f.write_bytes(want.replace(b"\n", b"\r\n"))
    ts = rec.versions[-1].ts.timestamp()
    os.utime(f, (ts, ts))
    rep = api.verify(api.scan(t.claude))
    item = next(i for i in rep.items if i.path.endswith("/proj/a.py"))
    assert not item.match and "line endings" in (item.reason or "")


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
    assert calls.index((1, 1)) == calls.count((0, 1))  # ticks inside the file come first
    assert calls.count((1, 1)) == 1 + len(idx.files)  # transcript, then one per file


def test_version_at_and_diff(tmp_path: Path) -> None:
    t = build("edit_chain_no_original", tmp_path / "e")
    rec = next(iter(api.scan(t.claude).files.values()))
    first, last = rec.versions[0], rec.versions[-1]
    assert api.version_at(rec) is rec.best
    assert first.ts is not None and api.version_at(rec, first.ts) is first
    d = api.unified_diff(first, last)
    assert "-a = 1" in d and "+a = 10" in d and "+b = 20" in d
    assert api.unified_diff(None, first).count("+") >= 2


def test_verify_stale_match(tmp_path: Path) -> None:
    t = build("bash_sed_i", tmp_path / "s")
    disk = Path(next(iter(api.scan(t.claude).files)))
    assert api.verify(api.scan(t.claude)).stale_match == 0  # disk differs from best
    disk.write_bytes(b"foo\n")  # the untracked command did not really change it
    rep = api.verify(api.scan(t.claude))
    assert rep.stale_match == 1 and rep.checked == 0 and rep.percent == 0.0


@pytest.mark.parametrize(
    ("name", "file", "data", "stale"),
    [
        ("bash_sed_i", "s.txt", b"foo\n", True),
        ("stale_then_rewritten", "k.txt", b"keep\n", False),
    ],
)
def test_disk_equal_to_best_is_match(
    name: str, file: str, data: bytes, stale: bool, tmp_path: Path
) -> None:
    t = build(name, tmp_path / name)
    path = next(p for p in api.scan(t.claude).files if Path(p).name == file)
    Path(path).write_bytes(data)  # equals best, whatever happened after it
    idx = api.scan(t.claude)
    rec = idx.files[path]
    assert rec.disk is api.DiskStatus.MATCH
    assert (rec.stale_by is not None) is stale
    rep = api.verify(idx)
    assert rep.checked == 0 and rep.stale_match == 1
    matches = sum(r.disk is api.DiskStatus.MATCH for r in idx.files.values())
    assert matches == rep.exact + rep.stale_match


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs here")
def test_disk_status_never_opens_special_files(tmp_path: Path) -> None:
    t = build("write_update", tmp_path / "w")
    p = t.disk / "proj" / "a.py"
    p.unlink()
    os.mkfifo(p)  # opening this for reading would block forever
    idx = api.scan(t.claude)
    rec = idx.files[next(iter(idx.files))]
    assert rec.disk is api.DiskStatus.CHANGED
    rep = api.verify(idx)
    assert rep.checked == 0
    p.unlink()
    p.symlink_to(tmp_path)  # symlink to a dir: not followed into a read
    assert api.scan(t.claude).files[rec.path].disk is api.DiskStatus.CHANGED


def test_doctor_reuses_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from unrm.engine import core

    t = build("file_history", tmp_path / "fh")
    idx = api.scan(t.claude)
    monkeypatch.setattr(core, "scan", lambda *a, **k: pytest.fail("scanned twice"))
    rep = core.doctor(t.claude, index=idx)
    assert rep.sessions == 1 and rep.file_history_missing_backups == 1


def test_file_history_did_not_exist_only_is_not_listed(tmp_path: Path) -> None:
    # bug 7 (FT#9): a path whose only record is file-history's "did not exist yet" names a file
    # that was never there (e.g. realParentDir after a cd); listing it as missing is noise
    from tests.fixturegen import Tree

    t = Tree(tmp_path)
    s = t.session()
    s.write("real.txt", "x\n")
    s.snapshot({"real.txt": "x\n", "ghost.txt": None})
    t.finish()
    idx = api.scan(t.claude)
    assert not any(p.endswith("/ghost.txt") for p in idx.files)
    assert any(p.endswith("/real.txt") for p in idx.files)
