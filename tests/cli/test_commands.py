from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from unrm.cli import commands as cli
from unrm.cli.commands import app, parse_time
from unrm.engine import api
from unrm.engine.api import DiskStatus

from .fakes import FakeEngine, record, sample_index, ver

runner = CliRunner()


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, FakeEngine]:
    claude = tmp_path / "claude"
    claude.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("UNRM_CLAUDE_DIR", str(claude))
    eng = FakeEngine(sample_index(claude)).install(monkeypatch)
    return work, eng


def run(*args: str, input: str | None = None):
    return runner.invoke(app, list(args), input=input)


def js(result) -> dict:
    return json.loads(result.stdout)


# --- list / missing ------------------------------------------------------------


def test_list_json_keys(env) -> None:
    r = run("list", "--json")
    assert r.exit_code == 0, r.output
    files = js(r)["files"]
    assert [f["path"] for f in files] == sorted(f["path"] for f in files)
    assert set(files[0]) == {
        "path", "disk", "best", "best_source", "last_touched", "sessions", "versions",
        "binary", "removed_by", "moved_to",
    }  # fmt: skip


def test_global_json_flag_and_table(env) -> None:
    assert js(run("--json", "list"))["files"]
    r = run("--no-color", "list")
    assert r.exit_code == 0 and "README.md" in r.stdout


def test_list_filters(env) -> None:
    files = js(run("list", "--missing", "--json"))["files"]
    assert {f["disk"] for f in files} == {"missing"}
    files = js(run("list", "--glob", "*.py", "--json"))["files"]
    assert [f["path"] for f in files] == ["/proj/src/gone.py"]
    r = run("list", "--glob", "*.nope", "--json")
    assert r.exit_code == 1 and js(r) == {"files": []}
    assert run("list", "--since", "garbage").exit_code == 2


@pytest.mark.parametrize("cmd", ["missing", "deleted"])
def test_missing_and_alias(env, cmd: str) -> None:
    r = run(cmd, "--json")
    assert r.exit_code == 0
    by = {f["path"]: f for f in js(r)["files"]}
    assert by["/proj/src/removed.txt"]["removed_by"]["command"] == "rm -rf src/"
    r = run(cmd)
    assert "rm -rf src/" in r.stdout


def test_missing_claude_dir_is_usage_error(tmp_path: Path, env) -> None:
    assert run("--claude-dir", str(tmp_path / "nope"), "list").exit_code == 2


def test_verbose_prints_skip_counts(env) -> None:
    r = run("-v", "list")
    assert "bash_unparsed=2" in r.stderr


def test_no_args_not_tty_runs_list(env) -> None:
    r = run()
    assert r.exit_code == 0 and "README.md" in r.stdout


def test_no_args_tty_launches_tui(env, monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    work, _ = env
    seen: list[Path] = []
    fake = types.ModuleType("unrm.tui.app")
    fake.run = seen.append  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "unrm.tui.app", fake)
    monkeypatch.setattr(cli, "_stdout_is_tty", lambda: True)
    assert run().exit_code == 0
    assert seen == [work.parent / "claude"]
    monkeypatch.setitem(sys.modules, "unrm.tui.app", None)  # not built -> falls back to list
    r = run()
    assert r.exit_code == 0 and "README.md" in r.stdout


# --- show --------------------------------------------------------------------


def test_show(env) -> None:
    r = run("show", "/proj/src/gone.py", "--json")
    assert r.exit_code == 0
    d = js(r)
    assert d["path"] == "/proj/src/gone.py" and len(d["timeline"]) == 2
    assert set(d["timeline"][0]) == {
        "ts", "source", "quality", "session", "confirmed", "size", "sha256", "command",
        "note", "warnings", "diff",
    }  # fmt: skip
    assert d["timeline"][0]["diff"] is None and "+v2" in d["timeline"][1]["diff"]
    assert d["restore_version"] == 1
    d = js(run("show", "gone.py", "--json", "--no-diff", "--at", "2026-12-01T12:01:00Z"))
    assert len(d["timeline"]) == 1 and d["timeline"][0]["diff"] is None
    r = run("show", "gone.py")
    assert r.exit_code == 0 and "+v2" in r.stdout


def test_show_no_match_and_ambiguous(env) -> None:
    assert run("show", "nothing-here").exit_code == 1
    r = run("show", "/proj/*")
    assert r.exit_code == 1 and "match" in r.stderr


# --- restore -------------------------------------------------------------------


def test_restore_default_root(env) -> None:
    work, eng = env
    r = run("restore", "/proj/src/", "--json")
    assert r.exit_code == 0, r.output
    d = js(r)
    root = Path(d["root"])
    assert root.parent == work / "unrm-restored"
    assert (root / "proj/src/gone.py").read_bytes() == b"v2\n"
    assert (root / "proj/src/removed.txt").read_bytes() == b"data\n"
    assert set(d["items"][0]) == {
        "path", "target", "action", "partial", "quality", "source", "ts", "reason", "error",
    }  # fmt: skip


def test_restore_dry_run_creates_nothing(env) -> None:
    work, _ = env
    r = run("restore", "/proj/*", "--dry-run", "--json")
    assert r.exit_code == 0
    assert js(r)["dry_run"] is True
    assert list(work.iterdir()) == []


def test_restore_nothing_matched(env) -> None:
    assert run("restore", "/nope/x").exit_code == 1


def test_restore_unknown_only_is_nothing(env) -> None:
    r = run("restore", "/proj/odd.sh", "--json")
    assert r.exit_code == 1
    assert js(r)["items"][0]["action"] == "skip: nothing rebuildable"


def test_restore_partial_needs_flag(env) -> None:
    work, _ = env
    r = run("restore", "/proj/big.txt", "--json")
    assert r.exit_code == 1 and "yes-partial" in js(r)["items"][0]["reason"]
    r = run("restore", "/proj/big.txt", "--yes-partial", "--json", "--to", "out")
    assert r.exit_code == 4
    out = work / "out/proj/big.txt.unrm-partial"
    assert "lines 2–2 unknown" in out.read_text()


def test_restore_in_place(env, tmp_path: Path) -> None:
    work, eng = env
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "keep.txt").write_bytes(b"mine")
    p_new, p_keep = str(proj / "new.txt"), str(proj / "keep.txt")
    eng.index.files[p_new] = record(p_new, [ver(p_new, b"new\n")])
    eng.index.files[p_keep] = record(p_keep, [ver(p_keep, b"theirs")], DiskStatus.CHANGED)
    assert run("restore", p_new, "--in-place").exit_code == 2  # needs --project
    r = run("restore", p_new, p_keep, "--in-place", "--project", str(proj), "--json")
    assert r.exit_code == 0, r.output
    acts = {i["path"]: i["action"] for i in js(r)["items"]}
    assert acts == {p_new: "create", p_keep: "skip: exists"}
    assert (proj / "new.txt").read_bytes() == b"new\n"
    assert (proj / "keep.txt").read_bytes() == b"mine"
    r = run("restore", p_keep, "--in-place", "--project", str(proj))
    assert r.exit_code == 3  # only refusals


def test_restore_force_without_tty_refused(env, tmp_path: Path) -> None:
    r = run("restore", "/proj/src/gone.py", "--force", "--to", str(tmp_path / "o"))
    assert r.exit_code == 3
    assert not (tmp_path / "o").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="hard links on tmp")
def test_restore_force_with_tty_confirms(
    env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work, eng = env
    proj = tmp_path / "p2"
    proj.mkdir()
    f = proj / "f.txt"
    f.write_bytes(b"old")
    eng.index.files[str(f)] = record(str(f), [ver(str(f), b"new")], DiskStatus.CHANGED)
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    args = ("restore", str(f), "--in-place", "--project", str(proj), "--force")
    r = run(*args, input="n\n")
    assert r.exit_code == 3 and f.read_bytes() == b"old"
    r = run(*args, input="y\n")
    assert r.exit_code == 0 and f.read_bytes() == b"new"
    assert [p.read_bytes() for p in proj.glob("f.txt.unrm-bak-*")] == [b"old"]


def test_restore_refuses_claude_dir(env) -> None:
    work, _ = env
    r = run("restore", "/proj/src/gone.py", "--to", str(work.parent / "claude" / "x"), "--json")
    assert r.exit_code == 3
    assert js(r)["items"][0]["action"] == "skip: target inside claude dir"


def test_restore_root_exists_refused(env, monkeypatch: pytest.MonkeyPatch) -> None:
    work, _ = env
    from unrm.cli import safety

    real = safety.plan_restore
    monkeypatch.setattr(safety, "plan_restore", lambda *a, **k: real(*a, **k, now="fixed"))
    assert run("restore", "/proj/src/gone.py").exit_code == 0
    assert run("restore", "/proj/src/gone.py").exit_code == 3


def test_restore_loads_held_back_content(env, monkeypatch: pytest.MonkeyPatch) -> None:
    work, eng = env
    p = "/proj/lazy.txt"
    eng.index.files[p] = record(p, [ver(p, None)])  # EXACT but bytes held back
    monkeypatch.setattr(api, "content", lambda rec, v: b"lazy\n")
    r = run("restore", p, "--to", "o", "--json")
    assert r.exit_code == 0, r.output
    assert (work / "o/proj/lazy.txt").read_bytes() == b"lazy\n"


# --- verify / doctor -------------------------------------------------------------


def test_verify(env) -> None:
    d = js(run("verify", "--json"))
    assert d["checked"] == 2 and d["percent"] == 50.0
    assert d["by_source"] == {"Write": {"exact": 1, "checked": 2}}
    assert d["mismatches"] == [
        {"path": "/proj/x.py", "reason": "length 9 vs 8; first diff at byte 3 (line 1)"}
    ]
    assert "1/2" in run("verify").stdout


def test_doctor(env) -> None:
    r = run("doctor", "--json")
    assert r.exit_code == 0
    d = js(r)
    assert d["cleanup_period_days"] is None and d["cc_versions"] == {"2.0.0": 1}
    r = run("doctor")
    assert "warning" in r.stdout


# --- time parsing ------------------------------------------------------------------


def test_parse_time() -> None:
    now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
    assert parse_time("3h", now) == datetime(2026, 12, 11, 9, tzinfo=timezone.utc)
    assert parse_time("2d", now) == datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
    assert parse_time("2026-12-01T10:00:00Z") == datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    assert parse_time("2026-12-01T10:00:00+02:00") == datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
    d = parse_time("2026-12-01")
    assert d is not None and d.tzinfo is not None
    assert parse_time(None) is None
    with pytest.raises(typer.BadParameter):
        parse_time("yesterday-ish")
