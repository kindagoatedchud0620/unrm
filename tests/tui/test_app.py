from __future__ import annotations

import dataclasses
import threading
import time
from pathlib import Path

import pytest
from textual.widgets import DataTable, Static

from tests.fixturegen import Tree
from tests.tui import fakes
from unrm.cli import safety
from unrm.engine import api, core, records
from unrm.tui.app import RestoreScreen, UnrmApp, matches

pytestmark = pytest.mark.asyncio


@pytest.fixture
def fake(monkeypatch):
    index = fakes.make_index()

    def scan(claude_dir, flt=None, progress=None):
        if progress:
            progress(1, 1)
        return index

    fs = fakes.FakeSafety()
    monkeypatch.setattr(api, "scan", scan)
    monkeypatch.setattr(api, "unified_diff", fakes.fake_diff)
    monkeypatch.setattr(safety, "plan_restore", fs.plan_restore)
    monkeypatch.setattr(safety, "apply_plan", fs.apply_plan)
    return fs


def paths(app: UnrmApp) -> list[str]:
    t = app.query_one("#files", DataTable)
    return [str(t.get_row_at(i)[4]) for i in range(t.row_count)]


async def started(app: UnrmApp, pilot) -> None:
    await app.workers.wait_for_complete()
    await pilot.pause()


async def test_matches() -> None:
    assert matches("/a/B/c.py", "b/C")
    assert matches("/a/b/c.py", "*.PY")
    assert not matches("/a/b/c.py", "*.md")
    assert matches("/a/b/c1.py", "*c?.py")


async def test_lists_files_missing_first(fake) -> None:
    app = UnrmApp(Path("/fake"))
    async with app.run_test() as pilot:
        await started(app, pilot)
        assert paths(app) == [
            "/proj/docs/Notes.txt",
            "/proj/src/gone.py",
            "/proj/README.md",
            "/proj/src/app.py",
        ]
        t = app.query_one("#files", DataTable)
        assert [str(c) for c in t.get_row_at(0)[1:3]] == ["missing", "exact"]


async def test_search_narrows_and_glob(fake) -> None:
    app = UnrmApp(Path("/fake"))
    async with app.run_test() as pilot:
        await started(app, pilot)
        await pilot.press("slash", *"NOTES")
        assert paths(app) == ["/proj/docs/Notes.txt"]
        await pilot.press("ctrl+a", "ctrl+k", *"*.py")  # clear, then glob
        assert set(paths(app)) == {"/proj/src/app.py", "/proj/src/gone.py"}
        await pilot.press("escape")
        assert app.focused is app.query_one("#files")


async def test_filters(fake) -> None:
    app = UnrmApp(Path("/fake"))
    async with app.run_test() as pilot:
        await started(app, pilot)
        await pilot.press("m")
        assert paths(app) == ["/proj/docs/Notes.txt", "/proj/src/gone.py"]
        await pilot.press("f")  # missing -> changed
        assert paths(app) == ["/proj/README.md"]
        await pilot.press("m")  # changed -> missing
        await pilot.press("m")  # missing -> all
        assert len(paths(app)) == 4


async def test_timeline_and_diff(fake) -> None:
    app = UnrmApp(Path("/fake"))
    async with app.run_test() as pilot:
        await started(app, pilot)
        tl = app.query_one("#timeline", DataTable)
        assert app.current is not None and app.current.path == "/proj/docs/Notes.txt"
        assert tl.row_count == 3
        last = tl.get_row_at(2)
        assert last[4].plain.startswith("unconfirmed") and last[4].style == "dim"
        assert last[3].plain == "sess0006"
        await pilot.press("tab")  # files -> timeline
        assert app.focused is tl
        await pilot.press("down", "enter")
        diff = app.query_one("#diff", Static).render()
        assert "-two" in str(diff) and "+TWO" in str(diff)


async def test_multiselect_restore_confirm(fake) -> None:
    app = UnrmApp(Path("/fake"))
    async with app.run_test() as pilot:
        await started(app, pilot)
        await pilot.press("space", "space", "r")  # marks rows 0 and 1
        assert len(fake.planned) == 1
        got = {v.path for v in fake.planned[0]}
        assert got == {"/proj/docs/Notes.txt", "/proj/src/gone.py"}
        idx = app.index
        assert idx is not None
        assert all(v is idx.files[v.path].best for v in fake.planned[0])
        assert fake.plan_kwargs[0] == {"claude_dir": Path("/fake")}  # default root, no force
        assert isinstance(app.screen, RestoreScreen)
        assert fake.applied == []
        await pilot.press("y")
        assert len(fake.applied) == 1
        plan = app.screen.query_one("#plan", DataTable)
        results = [str(plan.get_row_at(i)[3]) for i in range(plan.row_count)]
        assert results == ["ok", "error: disk full"]
        await pilot.press("escape")
        assert not isinstance(app.screen, RestoreScreen)


async def test_restore_cancel_does_not_apply(fake) -> None:
    app = UnrmApp(Path("/fake"))
    async with app.run_test() as pilot:
        await started(app, pilot)
        await pilot.press("r", "n")
        assert len(fake.planned) == 1 and fake.applied == []


async def test_help(fake) -> None:
    app = UnrmApp(Path("/fake"))
    async with app.run_test() as pilot:
        await started(app, pilot)
        await pilot.press("question_mark")
        assert type(app.screen).__name__ == "HelpScreen"
        await pilot.press("escape")
        assert type(app.screen).__name__ == "Screen"


async def test_stale_match_status_shown(fake, monkeypatch) -> None:
    index = fakes.make_index()
    rec = index.files["/proj/src/app.py"]  # MATCH
    rec.stale_by = rec.versions[2]
    monkeypatch.setattr(api, "scan", lambda claude_dir, flt=None, progress=None: index)
    app = UnrmApp(Path("/fake"))
    async with app.run_test() as pilot:
        await started(app, pilot)
        t = app.query_one("#files", DataTable)
        rows = {str(r[4]): str(r[1]) for r in (t.get_row_at(i) for i in range(t.row_count))}
        assert rows["/proj/src/app.py"] == "match (stale)"
        assert rows["/proj/README.md"] == "changed"


async def test_restore_notes_cut_long_stale_command(fake, monkeypatch) -> None:
    """The restore confirm reason cuts a long stale-by command like the CLI plan (9014579)."""
    cmd = "sed -i " + "s/a/b/;" * 50 + " gone.py"
    index = fakes.make_index()
    rec = index.files["/proj/src/gone.py"]  # MISSING
    rec.stale_by = dataclasses.replace(rec.versions[2], command=cmd)
    monkeypatch.setattr(api, "scan", lambda claude_dir, flt=None, progress=None: index)
    app = UnrmApp(Path("/fake"))
    async with app.run_test() as pilot:
        await started(app, pilot)
        app.query_one("#files", DataTable).move_cursor(row=paths(app).index("/proj/src/gone.py"))
        await pilot.pause()
        await pilot.press("r")
        (row,) = _plan_rows(app)
        assert "older than last change (`" + cmd[:59] + "…`" in row[2]
        assert cmd not in row[2]


@pytest.mark.parametrize(
    ("mod", "name", "n"),
    [(records, "parse_ts", 2000), (core, "_record", 1000)],
    ids=["in-transcript", "per-file"],
)
async def test_quit_cancels_scan(monkeypatch, tmp_path, mod, name, n) -> None:
    """RT-36: q stops the real engine scan within 1 s, inside one big transcript and
    (item 14) in the per-file record-building loop after every transcript has streamed."""
    t = Tree(tmp_path)
    s = t.session()
    for i in range(1000):
        s.write(f"f{i}.txt", "x\n")
    t.finish()  # one transcript, 2000 decoded records
    real, real_scan = getattr(mod, name), api.scan
    calls = 0
    mid, stopped, abort = threading.Event(), threading.Event(), threading.Event()
    stop_at = [0.0]

    def slow(*a):
        nonlocal calls
        calls += 1
        if calls == 20:
            mid.set()
        if not abort.is_set():
            time.sleep(0.01)  # uncancelled: >= 1000 calls x 10 ms > 10 s, so stopped.wait(5) fails
        return real(*a)

    def scan(*a, **k):
        try:
            return real_scan(*a, **k)
        finally:
            stop_at[0] = time.perf_counter()
            stopped.set()

    monkeypatch.setattr(mod, name, slow)
    monkeypatch.setattr(api, "scan", scan)
    app = UnrmApp(t.claude)
    try:
        async with app.run_test() as pilot:
            assert mid.wait(10)
            t0 = time.perf_counter()
            await pilot.press("q")
        assert stopped.wait(5)
        assert stop_at[0] - t0 < 1.0
        assert calls < n
    finally:
        abort.set()


# --- review fixes: partial confirm, ok count, stale marker, escapes ----------------


@pytest.fixture
def real_safety(monkeypatch, tmp_path):
    """Real plan/apply into tmp; index with a partial, an exact, a stale and an evil path."""
    from dataclasses import replace

    from unrm.engine.api import DiskStatus, Quality, Source

    monkeypatch.chdir(tmp_path)
    exact = fakes.record("/proj/a.txt", DiskStatus.MISSING, 1)
    wv = replace(exact.best, warnings=("dup ignored",))
    exact.versions[exact.versions.index(exact.best)] = wv
    exact.best = wv
    part = fakes.record("/proj/b.txt", DiskStatus.MISSING, 2)
    pv = replace(part.best, quality=Quality.PARTIAL, known_lines=((1, 2),))
    part.best, part.versions[1] = pv, pv
    stale = fakes.record("/proj/\x1b[31m‮s.txt", DiskStatus.MISSING, 3)
    sed = replace(
        stale.versions[2], quality=Quality.UNKNOWN, source=Source.BASH_UNTRACKED,
        confirmed=True, command="sed -i x", note=None,
    )  # fmt: skip
    stale.versions[2] = sed
    stale.stale_by = sed
    index = api.Index({r.path: r for r in (exact, part, stale)}, fakes.make_index().stats)
    monkeypatch.setattr(api, "scan", lambda claude_dir, flt=None, progress=None: index)
    monkeypatch.setattr(api, "unified_diff", fakes.fake_diff)
    real, n = safety.plan_restore, iter(range(100))
    # two restores within one second would share the default timestamped root
    monkeypatch.setattr(safety, "plan_restore", lambda *a, **k: real(*a, **k, now=f"r{next(n)}"))
    return tmp_path


def _plan_rows(app) -> list[list[str]]:
    t = app.screen.query_one("#plan", DataTable)
    return [[str(c) for c in t.get_row_at(i)] for i in range(t.row_count)]


async def test_partial_needs_second_confirm_and_ok_count(real_safety) -> None:
    app = UnrmApp(real_safety / "claude")
    async with app.run_test() as pilot:
        await started(app, pilot)
        await pilot.press("space", "space", "space", "r")
        rows = _plan_rows(app)
        acts = sorted(r[1] for r in rows)
        assert acts == ["create", "create", "partial (press p to include)"]
        a_row = next(r for r in rows if "a.txt" in r[0])
        assert "warning: dup ignored" in a_row[2]
        hint = str(app.screen.query_one("#restore-hint").render())
        assert "p: also write 1 partial" in hint
        await pilot.press("y")
        title = str(app.screen.query_one("#restore-title").render())
        assert "(2 ok, 1 skipped, 0 errors)" in title
        results = {Path(r[0]).name: r[3] for r in _plan_rows(app)}  # either separator
        assert results["b.txt.unrm-partial"] == "skipped" and results["a.txt"] == "ok"
        assert not list(real_safety.rglob("*.unrm-partial"))
        await pilot.press("escape", "r")
        await pilot.press("p")
        assert "create" in {r[1] for r in _plan_rows(app) if "b.txt" in r[0]}
        await pilot.press("y")
        assert len(list(real_safety.rglob("b.txt.unrm-partial"))) == 1


async def test_stale_marker_and_escaped_paths(real_safety) -> None:
    app = UnrmApp(real_safety / "claude")
    async with app.run_test() as pilot:
        await started(app, pilot)
        t = app.query_one("#files", DataTable)
        rows = [[str(c) for c in t.get_row_at(i)] for i in range(t.row_count)]
        assert next(r for r in rows if "a.txt" in r[4])[2] == "exact (!)"
        evil = next(r for r in rows if "s.txt" in r[4])
        assert evil[2] == "exact (stale)"
        assert "\x1b" not in evil[4] and "‮" not in evil[4]
        assert "\\x1b" in evil[4] and "\\u202e" in evil[4]
        t.move_cursor(row=rows.index(evil))
        await pilot.pause()
        tl = app.query_one("#timeline", DataTable)
        assert "best is stale" in tl.get_row_at(2)[4].plain
        await pilot.press("r")
        (row,) = _plan_rows(app)
        assert "older than last change (`sed -i x`" in row[2]
        assert "\x1b" not in row[0] and "‮" not in row[0]
