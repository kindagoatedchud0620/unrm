from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from textual.widgets import DataTable, Static

from tests.tui import fakes
from unrm.cli import safety
from unrm.engine import api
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


async def test_quit_cancels_scan(monkeypatch) -> None:
    started_evt, stopped = threading.Event(), threading.Event()

    def slow_scan(claude_dir, flt=None, progress=None):
        try:
            for i in range(10_000):
                progress(i, 10_000)
                started_evt.set()
                time.sleep(0.01)
        finally:
            stopped.set()
        raise AssertionError("scan was not cancelled")

    monkeypatch.setattr(api, "scan", slow_scan)
    app = UnrmApp(Path("/fake"))
    async with app.run_test() as pilot:
        assert started_evt.wait(5)
        await pilot.press("q")
    assert stopped.wait(5)
