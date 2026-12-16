from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from itertools import pairwise
from pathlib import Path

import pytest
import typer
from hypothesis import given, settings
from hypothesis import strategies as st
from typer.testing import CliRunner

from unrm.cli import commands as cli
from unrm.cli.commands import app, parse_time
from unrm.cli.text import local_ts
from unrm.engine import api, paths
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
        "binary", "removed_by", "moved_to", "stale", "stale_by",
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
    assert r.exit_code == 1 and js(r)["items"][0]["action"] == "skip: partial (use --yes-partial)"
    r = run("restore", "/proj/big.txt", "--yes-partial", "--json", "--to", "out")
    assert r.exit_code == 4
    out = work / "out/proj/big.txt.unrm-partial"
    assert "lines 2–2 unknown" in out.read_text(encoding="utf-8")


def test_restore_in_place(env, tmp_path: Path) -> None:
    work, eng = env
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "keep.txt").write_bytes(b"mine")
    p_new, p_keep = (paths.canon((proj / n).as_posix()) or "" for n in ("new.txt", "keep.txt"))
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
    assert r.exit_code == 1  # exists only: nothing written, not a safety refusal


def test_restore_expands_tilde_in_project_and_to(
    env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work, eng = env
    home = tmp_path / "home"
    (home / "x").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))  # Windows' expanduser reads this
    p = paths.canon((home / "x" / "new.txt").as_posix()) or ""
    eng.index.files[p] = record(p, [ver(p, b"new\n")])
    r = run("restore", p, "--in-place", "--project=~/x", "--json")
    assert r.exit_code == 0, r.output
    assert [i["action"] for i in js(r)["items"]] == ["create"]
    assert (home / "x" / "new.txt").read_bytes() == b"new\n"
    r = run("restore", "/proj/src/gone.py", "--to=~/out", "--json")
    assert r.exit_code == 0, r.output
    assert (home / "out" / "proj" / "src" / "gone.py").is_file()
    assert not (work / "~").exists()


def test_in_place_without_project_says_how(env) -> None:
    r = run("restore", "x", "--in-place")
    assert r.exit_code == 2
    assert "--in-place needs --project <folder>, e.g. --project ." in r.stderr
    assert "Invalid value" not in r.output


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
    k = paths.canon(str(f)) or ""  # engine key: /private/var/... is /var/... on macOS
    eng.index.files[k] = record(k, [ver(k, b"new")], DiskStatus.CHANGED)
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    args = ("restore", str(f), "--in-place", "--project", str(proj), "--force")
    r = run(*args, input="n\n")
    assert r.exit_code == 1 and f.read_bytes() == b"old"
    r = run(*args, input="y\n")
    assert r.exit_code == 0 and f.read_bytes() == b"new"
    assert [p.read_bytes() for p in proj.glob("f.txt.unrm-bak-*")] == [b"old"]


# Rule 4 / RT-14: an existing file is replaced only with --force and a yes in a terminal.
@pytest.mark.parametrize("mode", ["in_place", "to"])
@pytest.mark.parametrize(
    ("flags", "tty", "answer", "code"),
    [
        pytest.param((), True, "y\n", 1, id="no-force"),
        pytest.param(("--force",), False, "y\n", 3, id="force-no-tty"),
        pytest.param(("--force",), True, "n\n", 1, id="force-declined"),
        pytest.param(("--force",), True, "\n", 1, id="force-default-no"),
    ],
)
def test_no_overwrite_without_force_and_confirm(
    env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode, flags, tty, answer, code
) -> None:
    work, eng = env
    if mode == "in_place":
        p2 = tmp_path / "p2"
        p2.mkdir()
        f = p2 / "f.txt"
        k = paths.canon(f.as_posix()) or ""
        where: tuple[str, ...] = ("--in-place", "--project", str(p2))
    else:
        f = work / "out/proj/f.txt"
        f.parent.mkdir(parents=True)
        k = "/proj/f.txt"
        where = ("--to", "out")
    f.write_bytes(b"old")
    eng.index.files[k] = record(k, [ver(k, b"new")], DiskStatus.CHANGED)
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: tty)
    r = run("restore", k, *where, *flags, input=answer)
    assert r.exit_code == code, r.output
    assert f.read_bytes() == b"old"
    assert sorted(p.name for p in f.parent.iterdir()) == ["f.txt"]


def test_restore_refuses_claude_dir(env) -> None:
    work, _ = env
    r = run("restore", "/proj/src/gone.py", "--to", str(work.parent / "claude" / "x"), "--json")
    assert r.exit_code == 3
    assert js(r)["items"][0]["action"] == "skip: target inside claude dir"


def test_restore_same_second_gets_new_root(env, monkeypatch: pytest.MonkeyPatch) -> None:
    work, _ = env
    from unrm.cli import safety

    real = safety.plan_restore
    monkeypatch.setattr(safety, "plan_restore", lambda *a, **k: real(*a, **k, now="fixed"))
    assert run("restore", "/proj/src/gone.py").exit_code == 0
    assert run("restore", "/proj/src/gone.py").exit_code == 0
    assert (work / "unrm-restored" / "fixed-2").is_dir()


def test_restore_lost_race_reports_new_root(env, monkeypatch: pytest.MonkeyPatch) -> None:
    work, _ = env
    from unrm.cli import safety

    real_plan, real_apply = safety.plan_restore, safety.apply_plan
    monkeypatch.setattr(safety, "plan_restore", lambda *a, **k: real_plan(*a, **k, now="fixed"))

    def racing(plan, **k):
        plan.root.mkdir(parents=True)  # someone else takes the planned folder first
        return real_apply(plan, **k)

    monkeypatch.setattr(safety, "apply_plan", racing)
    r = run("restore", "/proj/src/gone.py", "--json")
    assert r.exit_code == 0, r.output
    d = js(r)
    root = Path(d["root"])
    target = Path(d["items"][0]["target"])
    assert root.name == "fixed-2"
    assert target.is_relative_to(root) and target.is_file()
    assert list((work / "unrm-restored" / "fixed").iterdir()) == []


GIT_HINT = "add unrm-restored/ to .gitignore or use --to"


@pytest.mark.parametrize("kind", ["dir", "file"])
def test_restore_hints_gitignore_in_git_tree(
    env, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    work, _ = env
    if kind == "dir":
        (work / ".git").mkdir()
    else:  # worktrees and submodules have a .git file
        (work / ".git").write_text("gitdir: /nowhere\n")
    sub = work / "a" / "b"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)  # the walk has to go up to find .git
    r = run("restore", "/proj/src/gone.py")
    assert r.exit_code == 0, r.output
    assert r.stderr.count(GIT_HINT) == 1
    assert GIT_HINT not in r.stdout
    r = run("restore", "/proj/src/gone.py", "--json")
    assert r.exit_code == 0, r.output
    assert "root" in js(r)
    assert GIT_HINT not in r.stdout
    assert GIT_HINT in r.stderr


def test_restore_no_git_hint_when_not_needed(env) -> None:
    work, _ = env
    r = run("restore", "/proj/src/gone.py")
    assert r.exit_code == 0, r.output
    assert GIT_HINT not in r.stderr
    (work / ".git").mkdir()
    r = run("restore", "/proj/src/gone.py", "--dry-run")
    assert GIT_HINT not in r.stdout and GIT_HINT not in r.stderr
    r = run("restore", "/proj/src/gone.py", "--to", str(work / "out"))
    assert r.exit_code == 0, r.output
    assert GIT_HINT not in r.stderr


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


# --- review fixes (fresh-eyes H/M/L, red-team RT-07/10) -------------------------------


def _stale(eng: FakeEngine) -> str:
    p = "/proj/s.txt"
    good = ver(p, b"old\n")
    sed = ver(
        p, None, quality=api.Quality.UNKNOWN, source=api.Source.BASH_UNTRACKED, minutes=3,
        command="sed -i s/a/b/ s.txt",
    )  # fmt: skip
    rec = record(p, [good, sed])
    rec.stale_by = sed
    eng.index.files[p] = rec
    return p


def test_dry_run_says_nothing_written(env) -> None:
    work, _ = env
    r = run("restore", "gone.py", "--dry-run")
    assert r.exit_code == 0
    first = r.stdout.splitlines()[0]
    assert first == "DRY RUN — nothing written; this folder will not be created"
    assert "would create" in r.stdout and "wrote" not in r.stdout
    assert list(work.iterdir()) == []


def test_real_restore_summary(env) -> None:
    r = run("restore", "/proj/", "--to", "out")
    assert r.exit_code == 0
    last = r.stdout.strip().splitlines()[-1]
    assert last.startswith("wrote 3 file(s) to ") and last.endswith("; skipped 2")
    assert "would" not in r.stdout


def test_stale_exact_marked_everywhere(env) -> None:
    _, eng = env
    p = _stale(eng)
    f = next(f for f in js(run("list", "--json"))["files"] if f["path"] == p)
    assert f["best"] == "exact" and f["stale"] is True
    assert f["stale_by"]["source"] == "Bash (untracked write)"
    assert f["stale_by"]["command"].startswith("sed -i")
    assert "exact (stale)" in run("missing").stdout
    out = run("show", p).stdout
    assert "exact (stale)" in out and "stale:" in out
    item = js(run("restore", p, "--dry-run", "--json"))["items"][0]
    assert item["action"] == "create"
    assert item["reason"].startswith("older than last change (`sed -i s/a/b/ s.txt` at ")
    # not stale before the sed
    other = js(run("list", "--json"))["files"]
    assert not next(f for f in other if f["path"] == "/proj/README.md")["stale"]


def test_disk_equal_to_best_json_says_match(fixture_tree) -> None:
    t = fixture_tree("bash_sed_i")
    args = ("--claude-dir", str(t.claude))
    (f,) = js(run(*args, "list", "--json"))["files"]
    assert f["disk"] == "changed"
    Path(f["path"]).write_bytes(b"foo\n")
    (f,) = js(run(*args, "list", "--json"))["files"]
    assert f["disk"] == "match" and f["stale"] is True
    assert f["stale_by"]["source"] == "Bash (untracked write)"
    rep = js(run(*args, "verify", "--json"))
    assert rep["stale_match"] == 1 and rep["exact"] == 0 and rep["checked"] == 0


def test_stale_match_status_label(env) -> None:
    _, eng = env
    p = _stale(eng)
    eng.index.files[p].disk = DiskStatus.MATCH
    out = run("list").stdout
    assert "match (stale)" in out
    readme = next(line for line in out.splitlines() if "README.md" in line)
    assert "match" in readme and "(stale)" not in readme
    assert "match (stale)" in run("show", p).stdout


def test_restore_unique_suffix_and_hint(env) -> None:
    r = run("restore", "src/gone.py", "--dry-run", "--json")
    assert r.exit_code == 0 and [i["path"] for i in js(r)["items"]] == ["/proj/src/gone.py"]
    r = run("restore", "nope.py")
    assert r.exit_code == 1 and "unrm list --glob '*nope.py'" in r.stderr


def test_restore_ambiguous_suffix(env) -> None:
    _, eng = env
    eng.index.files["/other/src/gone.py"] = record("/other/src/gone.py", [ver("/x", b"x")])
    r = run("restore", "gone.py", "--dry-run")
    assert r.exit_code == 1 and "2 files match" in r.stderr


def test_restore_at_before_first_version(env) -> None:
    r = run("restore", "removed.txt", "--at", "2020-01-01", "--dry-run", "--json")
    assert r.exit_code == 1
    (item,) = js(r)["items"]
    assert item["action"] == "skip: nothing rebuildable"
    assert item["reason"].startswith("no version at or before 2020-01-01 00:00:00 (first seen ")
    assert item["quality"] == "exact"  # first-seen version, never the later rm


def test_no_bytes_grammar(env) -> None:
    item = js(run("restore", "/proj/odd.sh", "--json"))["items"][0]
    assert item["reason"] == "no bytes (unknown version)"


def test_restore_project_filters(env, tmp_path: Path) -> None:
    r = run("restore", "/proj/", "--project", "/proj/src", "--dry-run", "--json")
    assert {i["path"] for i in js(r)["items"]} == {"/proj/src/gone.py", "/proj/src/removed.txt"}
    r = run("restore", "/proj/README.md", "--project", "/proj/src", "--dry-run")
    assert r.exit_code == 1 and "--project" in r.stderr


def test_show_seconds_and_tz(env) -> None:
    out = run("show", "gone.py").stdout
    assert ":00:00" in out or ":05:00" in out  # HH:MM:SS
    assert "times are local (" in out


def test_verify_nothing_to_check(env, monkeypatch: pytest.MonkeyPatch) -> None:
    from collections import Counter

    monkeypatch.setattr(api, "verify", lambda index: api.VerifyReport(0, 0, Counter(), []))
    r = run("verify")
    assert r.exit_code == 0 and "nothing to verify (4 files missing/changed)" in r.stdout


def test_verify_mismatch_wording(env) -> None:
    out = run("verify").stdout
    assert "differs from disk (may be later edits)" in out


def _plain(text: str) -> str:
    # CI (GITHUB_ACTIONS) makes Rich emit ANSI styling in help; compare on plain text
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def test_help_epilog_and_metavars(env) -> None:
    out = _plain(run("--help").stdout)
    for s in ("ISO-8601", "Exit codes", "default 30 days", "TUI", "deleted"):
        assert s in out, s
    assert "<int>" not in out and "--json                <bool>" not in out
    out = _plain(run("restore", "--help").stdout)
    assert "mirrors" in out and ".unrm-bak" in out and "--project" in out
    assert "a = yes to the rest" in " ".join(out.split())


def test_moved_to_shown(env) -> None:
    _, eng = env
    p = "/proj/a.txt"
    mv = ver(p, None, quality=api.Quality.ABSENT, source=api.Source.BASH_MV, command="mv a b")
    rec = record(p, [ver(p, b"a"), mv])
    rec.removed_by, rec.moved_to = mv, "/proj/b.txt"
    eng.index.files[p] = rec
    assert "`mv a b` → /proj/b.txt" in run("missing").stdout


def test_empty_list_says_so(env) -> None:
    r = run("list", "--glob", "*.nope")
    assert r.exit_code == 1 and "no files match" in r.stderr and "path" not in r.stdout


def test_claude_dir_hint(tmp_path: Path, env) -> None:
    r = run("--claude-dir", str(tmp_path / "nope"), "list")
    assert "UNRM_CLAUDE_DIR" in r.stderr


def test_doctor_retention_line(env) -> None:
    out = run("doctor").stdout
    assert "log retention: 30 days (Claude Code default" in out and "times are local" in out


def test_display_root_private_alias() -> None:
    from unrm.cli.text import display_root

    if sys.platform == "darwin":
        assert display_root("/private/tmp/x") == "/tmp/x"
    assert display_root("/home/a") == "/home/a"


EVIL = [
    "/x/\x1b[31mred\x1b[0m.txt",
    "/x/‮gnp.exe",
    "/x/\x1b]52;c;aGk=\x07clip",
    "/x/[bold]markup[/bold]\x9b.txt",
    "/x/a\u200bb:warning:\u2028.txt",
]


@pytest.mark.parametrize("cmd", [["list"], ["missing"], ["restore", "/x/", "--dry-run"]])
def test_terminal_output_has_no_control_chars(env, cmd: list[str]) -> None:
    _, eng = env
    for p in EVIL:
        eng.index.files[p] = record(p, [ver(p, b"z", command="\x1b[2Jcmd")])
    r = run(*cmd)
    out = r.stdout + r.stderr
    for bad in ("\x1b", "‮", "\x07", "\x9b", "\u200b", "\u2028", "⚠"):
        assert bad not in out
    assert ":warning:" in out and "\\u200b" in out
    assert "\\x1b" in out and "\\u202e" in out
    assert "[bold]markup[/bold]" in out  # Rich markup in a path is shown, not applied
    if cmd[0] == "list":
        j = run("list", "--json").stdout
        assert "‮" not in j and "\\u202e" in j and "\\u001b" in j
        assert "\u2028" not in j and "\\u2028" in j
        assert json.loads(j)["files"]


def test_show_escapes_path_note_and_diff(env) -> None:
    _, eng = env
    p = "/x/\x1b]0;title\x07.py"
    eng.index.files[p] = record(p, [ver(p, b"a\n"), ver(p, b"\x1b[31mb\n", minutes=1)])
    out = run("show", p).stdout
    assert "\x1b" not in out and "\x07" not in out and "\\x1b" in out


def test_claude_config_dir_env_is_default(tmp_path, monkeypatch) -> None:
    from typer.testing import CliRunner

    from unrm.cli.commands import app

    monkeypatch.delenv("UNRM_CLAUDE_DIR", raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "nowhere"))
    res = CliRunner().invoke(app, ["doctor"])
    assert "nowhere" in res.output


# --- round 2: RT-11, 21, 22, 26 -------------------------------------------------

_OUT_OF_RANGE = ["99999999999d", "999999999h", "0001-01-01T00:00:00+14:00",
                 "9999-12-31T23:59:59-14:00", "0001-01-01", "9999-12-31"]  # fmt: skip


@pytest.mark.parametrize("t", _OUT_OF_RANGE)
def test_parse_time_out_of_range_is_bad_parameter(env, t: str) -> None:
    for args in (["restore", "/", "--at", t, "--dry-run"], ["list", "--since", t]):
        r = run(*args)
        assert r.exit_code == 2, r.output
        assert isinstance(r.exception, SystemExit), r.exception
        assert "out of range" in r.output and "Traceback" not in r.output


def test_local_ts_survives_oserror() -> None:
    class Edge(datetime):
        def astimezone(self, tz=None):  # type: ignore[no-untyped-def,override]
            raise OSError(22, "Invalid argument")  # Windows, outside 1970..3000

    assert local_ts(Edge(1, 1, 1, tzinfo=timezone.utc)).endswith("00:00:00 UTC")


@settings(max_examples=500)
@given(s=st.text())
def test_parse_time_total(s: str) -> None:
    try:
        dt = parse_time(s)
    except typer.BadParameter:
        return
    assert isinstance(dt, datetime) and dt.tzinfo is not None


def test_suffix_with_project_disambiguates(env) -> None:
    _, eng = env
    for p in ("/p1/a.txt", "/p2/a.txt"):
        eng.index.files[p] = record(p, [ver(p, p.encode())])
    r = run("restore", "a.txt", "--project", "/p1", "--dry-run", "--json")
    assert r.exit_code == 0, r.output
    assert [i["path"] for i in js(r)["items"]] == ["/p1/a.txt"]
    assert run("restore", "a.txt", "--dry-run").exit_code == 1  # still ambiguous without it
    r = run("show", "a.txt", "--project", "/p2", "--json")
    assert r.exit_code == 0 and js(r)["path"] == "/p2/a.txt"


DUP = "a duplicate record with the same id but different content was ignored"


def test_warned_version_marked_everywhere(env) -> None:
    from dataclasses import replace

    _, eng = env
    p = "/proj/w.txt"
    v = replace(ver(p, b"w\n"), warnings=(DUP,))
    eng.index.files[p] = record(p, [v])
    row = next(ln for ln in run("list").stdout.splitlines() if "w.txt" in ln)
    assert "exact (!)" in row
    out = run("show", p).stdout
    assert "exact (!)" in out and f"warning: {DUP}" in out
    item = js(run("restore", p, "--dry-run", "--json"))["items"][0]
    assert f"warning: {DUP}" in (item["reason"] or "")
    assert "warning:" in run("restore", p, "--dry-run").stdout


def test_doctor_shows_dup_conflicts(env, monkeypatch: pytest.MonkeyPatch) -> None:
    from unrm.engine import core

    _, eng = env
    claude = eng.index.stats.claude_dir
    (claude / "projects").mkdir()
    eng.index.stats.skipped["dup_conflict"] = 3
    monkeypatch.setattr(core, "doctor", lambda d, index=None: eng.doctor(d))
    assert "conflicting duplicate records ignored: 3" in run("doctor").stdout
    eng.index.stats.skipped["dup_conflict"] = 0
    assert "conflicting duplicate" not in run("doctor").stdout


def _at_index(eng: FakeEngine) -> None:
    b, a = "/p1/b.txt", "/p1/a.txt"
    unk = ver(b, None, quality=api.Quality.UNKNOWN, source=api.Source.BASH_UNTRACKED,
              minutes=25, command="sed -i s/a/b/ b.txt")  # fmt: skip
    eng.index.files[b] = record(b, [ver(b, b"v1\n", minutes=20), unk, ver(b, b"v2\n", minutes=29)])
    rm = ver(a, None, quality=api.Quality.ABSENT, source=api.Source.BASH_RM, minutes=10,
             command="rm a.txt")  # fmt: skip
    eng.index.files[a] = record(a, [ver(a, b"a\n"), rm])


def test_restore_at_after_unknown_notes_stale(env) -> None:
    _, eng = env
    _at_index(eng)
    r = run("restore", "/p1/b.txt", "--at", "2026-12-01T12:26:00Z", "--dry-run", "--json")
    (item,) = js(r)["items"]
    assert item["action"] == "create" and item["ts"].startswith("2026-12-01T12:20")
    assert "stale at T: `sed -i s/a/b/ b.txt` at " in item["reason"]
    r = run("restore", "/p1/b.txt", "--at", "2026-12-01T12:30:00Z", "--dry-run", "--json")
    assert not js(r)["items"][0]["reason"]


def test_restore_plan_shortens_stale_command_unless_verbose(env) -> None:
    _, eng = env
    q, s = api.Quality, api.Source
    cmd = "sed -i " + "s/a/b/;" * 50 + " st.txt"
    cut = cmd[:59] + "…"
    p, b = "/proj/st.txt", "/q/at.txt"
    sed = ver(p, None, quality=q.UNKNOWN, source=s.BASH_UNTRACKED, minutes=1, command=cmd)
    eng.index.files[p] = rec = record(p, [ver(p, b"x\n"), sed])
    rec.stale_by = sed
    unk = ver(b, None, quality=q.UNKNOWN, source=s.BASH_UNTRACKED, minutes=25, command=cmd)
    eng.index.files[b] = record(b, [ver(b, b"v1\n", minutes=20), unk, ver(b, b"v2\n", minutes=29)])
    at = ("--at", "2026-12-01T12:26:00Z")
    for path, extra, lead in ((p, (), "older than last change"), (b, at, "stale at T")):
        args = ("restore", path, *extra, "--dry-run")
        out = _plain(run(*args).stdout)
        assert lead in out and f"`{cut}`" in out
        assert cmd not in out
        assert cmd in run("-v", *args).stdout
        (item,) = js(run(*args, "--json"))["items"]
        assert cmd in item["reason"]


def test_restore_usage_says_path(env) -> None:
    work, _ = env
    out = _plain(run("restore", "--help").stdout)
    assert "[OPTIONS] PATH..." in out and "{" not in out
    r = run("restore")
    out = _plain(r.output)
    assert r.exit_code == 2
    assert "restore needs a PATH" in out and "unrm restore src/app.py" in out
    assert list(work.iterdir()) == []
    r = run("--json", "restore")
    assert r.exit_code == 2 and js(r)["code"] == 2 and "restore needs a PATH" in js(r)["error"]


def test_help_has_no_braces(env) -> None:
    names = ["", *typer.main.get_command(app).commands]  # type: ignore[attr-defined]
    for name in names:
        r = run(*([name] if name else []), "--help")
        assert r.exit_code == 0, name
        assert "{" not in _plain(r.stdout), name
    assert "[OPTIONS] PATH" in _plain(run("show", "--help").stdout)
    assert "[OPTIONS] PATH..." in _plain(run("restore", "--help").stdout)
    r = run("show")
    assert r.exit_code == 2
    assert "show needs a PATH" in _plain(r.output) and "unrm show src/app.py" in _plain(r.output)
    r = run("--json", "show")
    assert r.exit_code == 2 and js(r)["code"] == 2 and "show needs a PATH" in js(r)["error"]


def test_restore_at_while_absent_notes_it(env) -> None:
    _, eng = env
    _at_index(eng)
    r = run("restore", "/p1/a.txt", "--at", "2026-12-01T12:15:00Z", "--dry-run", "--json")
    (item,) = js(r)["items"]
    assert item["action"] == "create"
    assert "file did not exist at T; restoring last content before it" in item["reason"]
    r = run("restore", "/p1/a.txt", "--at", "2026-12-01T12:05:00Z", "--dry-run", "--json")
    assert not js(r)["items"][0]["reason"]


# --- fix-plan 18-20: list / missing / show output (FT#3, FT#4, FT#6) ----------------------


def test_cmd_view_cuts_after_cleaning() -> None:
    from unrm.cli.text import cmd_view

    long = "rm -rf " + "d" * 300
    assert cmd_view(long) == long
    assert cmd_view(long, full=False) == long[:59] + "…"
    assert cmd_view("ls -la", full=False) == "ls -la"
    assert cmd_view("x" * 60, full=False) == "x" * 60
    assert cmd_view("python3 - <<'EOF'\nprint(1)\nEOF", full=False) == "python3 - <<'EOF'…"
    assert cmd_view("\n  ls\r\nmore", full=False) == "ls…"
    e = cmd_view("\x1b" * 20, full=False)  # cut after cleaning: 20 raw chars are 80 escaped
    assert e == "\\x1b" * 14 + "\\x1" + "…" and len(e) == 60 and "\x1b" not in e


def test_long_command_shortened_unless_verbose(env) -> None:
    _, eng = env
    q, s = api.Quality, api.Source
    p, p2, p3 = "/proj/long.txt", "/proj/script.txt", "/proj/st.txt"
    cmd = "\x1b[2Jrm -rf " + "d" * 300
    vis = "\\x1b[2Jrm -rf " + "d" * 300
    cmd2 = "python3 - <<'EOF'\n" + "import os\n" * 30 + "EOF"
    cmd3 = "sed -i " + "s/a/b/;" * 50 + " st.txt"
    for path, c in ((p, cmd), (p2, cmd2)):
        rm = ver(path, None, quality=q.ABSENT, source=s.BASH_RM, minutes=1, command=c)
        eng.index.files[path] = record(path, [ver(path, b"x\n"), rm])
    sed = ver(p3, None, quality=q.UNKNOWN, source=s.BASH_UNTRACKED, minutes=1, command=cmd3)
    eng.index.files[p3] = rec3 = record(p3, [ver(p3, b"x\n"), sed])
    rec3.stale_by = sed
    cut = vis[:59] + "…"
    out = run("missing").stdout
    assert "`" + cut + "`" in out and "`python3 - <<'EOF'…`" in out
    assert "d" * 60 not in out and "import os" not in out
    out = run("show", p).stdout
    assert out.count(cut) == 2 and "d" * 60 not in out
    out = run("show", p3).stdout
    assert "stale:" in out and out.count(cmd3[:59] + "…") == 2 and cmd3 not in out
    for args in (("missing",), ("show", p)):
        out = run("-v", *args).stdout
        assert vis in out and "\x1b" not in out
    assert "\\x0aimport os" in run("-v", "missing").stdout
    assert cmd3 in run("-v", "show", p3).stdout
    by = {f["path"]: f for f in js(run("missing", "--json"))["files"]}
    assert by[p]["removed_by"]["command"] == cmd and by[p2]["removed_by"]["command"] == cmd2
    assert js(run("show", p, "--json"))["timeline"][-1]["command"] == cmd
    assert js(run("show", p3, "--json"))["stale_by"]["command"] == cmd3
    assert "Show full commands" in _plain(run("--help").stdout)


def test_restorable_filter_and_count(env) -> None:
    _, eng = env
    assert "not rebuildable" not in run("missing").stderr
    for p in ("/proj/pic.png", "/proj/copied.bin"):
        eng.index.files[p] = record(
            p, [ver(p, None, quality=api.Quality.UNKNOWN, source=api.Source.BASH_CP)]
        )
    files = js(run("missing", "--json"))["files"]
    nb = sum(1 for f in files if not f["best"])
    assert nb == 2
    r = run("missing")
    assert f"{len(files)} file(s); times are local" in r.stderr
    assert f"\n{nb} not rebuildable (--restorable hides them)\n" in r.stderr
    assert "/proj/pic.png" in r.stdout
    r = run("missing", "--restorable")
    assert r.exit_code == 0
    assert "/proj/pic.png" not in r.stdout and "/proj/copied.bin" not in r.stdout
    assert f"{len(files) - nb} file(s); times are local" in r.stderr
    assert f"{nb} not rebuildable (hidden by --restorable)" in r.stderr
    kept = js(run("missing", "--restorable", "--json"))["files"]
    assert len(kept) == len(files) - nb and all(f["best"] for f in kept)
    assert js(run("deleted", "--restorable", "--json")) == {"files": kept}
    listed = js(run("list", "--json"))["files"]
    nb_all = sum(1 for f in listed if not f["best"])
    assert f"{nb_all} not rebuildable (" in run("list").stderr
    lr = js(run("list", "--restorable", "--json"))["files"]
    assert len(lr) == len(listed) - nb_all and all(f["best"] for f in lr)
    for k in [k for k, r_ in eng.index.files.items() if r_.best is not None]:
        del eng.index.files[k]
    r = run("missing", "--restorable")
    assert r.exit_code == 1
    assert "no files match" in r.stderr and "2 not rebuildable (hidden by --restorable)" in r.stderr


def test_show_says_where_a_moved_file_went(env) -> None:
    _, eng = env
    for path, dest in (("/proj/a.txt", "/proj/b.txt"), ("/proj/c.txt", "/proj/\x1b[31mred.txt")):
        mv = ver(path, None, quality=api.Quality.ABSENT, source=api.Source.BASH_MV,
                 minutes=1, command="mv x y")  # fmt: skip
        rec = record(path, [ver(path, b"a"), mv])
        rec.removed_by, rec.moved_to = mv, dest
        eng.index.files[path] = rec
    out = run("show", "/proj/a.txt").stdout
    assert "moved to /proj/b.txt" in out and out.count("/proj/b.txt") == 1
    assert "removed by `mv x y` in session" in out
    assert js(run("show", "/proj/a.txt", "--json"))["moved_to"] == "/proj/b.txt"
    out = run("show", "/proj/c.txt").stdout
    assert "moved to /proj/\\x1b[31mred.txt" in out and "\x1b" not in out


# --- fix-plan 21-23: JSON errors, --version, messages -------------------------


def _gone_twice(eng) -> None:
    eng.index.files["/other/src/gone.py"] = record("/other/src/gone.py", [ver("/x", b"x")])


def _plan_exists(*a, **k):
    raise FileExistsError("output folders already exist: unrm-restored/x[-2..-99]")


_JSON_ERRORS = [
    # (args, exit code, setup)
    (["--json", "--claude-dir", "{nope}", "list"], 2, None),
    (["--json", "--claude-dir", "{nope}"], 2, None),  # bare unrm, not a terminal: lists
    (["--claude-dir", "{nope}", "verify", "--json"], 2, None),
    (["list", "--json", "--since", "garbage"], 2, None),
    (["--json", "show", "nothing-here"], 1, None),
    (["show", "gone.py", "--json"], 1, _gone_twice),
    (["show", "gone.py", "--at", "garbage", "--json"], 2, None),
    (["restore", "/nope/x", "--json"], 1, None),
    (["restore", "/nope/x", "/nope/y", "--json"], 1, None),
    (["restore", "/proj/README.md", "--project", "/proj/src", "--json"], 1, None),
    (["restore", "gone.py", "--dry-run", "--json"], 1, _gone_twice),
    (["restore", "x", "--in-place", "--json"], 2, None),
    (["restore", "x", "--in-place", "--project", "/p", "--to", "o", "--json"], 2, None),
    (["restore", "/proj/src/gone.py", "--force", "--json"], 3, None),
    (["restore", "/proj/src/gone.py", "--json"], 3, "exists"),
    (["restore", "/", "--at", "99999999999d", "--json"], 2, None),
    (["--json", "show"], 2, None),  # Click: missing argument, after the root callback
    (["--json", "list", "--bogus"], 2, None),  # Click: unknown option
    (["--json", "nosuch"], 2, None),  # unknown command, before the root callback
    (["nosuch", "--json"], 2, None),  # --json behind an unknown command
    (["--json", "--bogus"], 2, None),  # root option error, raised in make_context
    (["list", "--json", "--bogus"], 2, None),  # the command's own --json, error before it parses
]


@pytest.mark.parametrize(("args", "code", "setup"), _JSON_ERRORS)
def test_json_errors_on_stdout(env, monkeypatch, tmp_path, args, code, setup) -> None:
    _, eng = env
    if setup == "exists":
        from unrm.cli import safety

        monkeypatch.setattr(safety, "plan_restore", _plan_exists)
    elif setup:
        setup(eng)
    r = run(*[a.format(nope=tmp_path / "nope") for a in args])
    assert r.exit_code == code, r.output
    d = js(r)
    assert d["code"] == code and isinstance(d["error"], str) and d["error"]
    assert set(d) <= {"error", "code", "details"}
    assert r.stderr == ""


def test_json_error_escapes_hostile_path(env) -> None:
    esc, rlo = chr(0x1B), chr(0x202E)  # terminal escape, bidi override
    arg = f"evil{esc}[2J{rlo}.py"
    r = run("--json", "show", arg)
    assert r.exit_code == 1 and esc not in r.stdout and rlo not in r.stdout
    assert arg in js(r)["error"]  # escaped on the wire, exact after decoding


def test_json_ambiguous_lists_candidates(env) -> None:
    _, eng = env
    _gone_twice(eng)
    d = js(run("--json", "show", "gone.py"))
    assert d["details"] == ["/other/src/gone.py", "/proj/src/gone.py"]


def test_version(tmp_path) -> None:
    import importlib.metadata

    want = f"unrm {importlib.metadata.version('unrm')}"
    r = run("--claude-dir", str(tmp_path / "nope"), "--version", "list")
    assert r.exit_code == 0 and r.stdout.strip() == want
    assert "--version" in _plain(run("--help").stdout)


def test_error_hint_not_folded(env) -> None:
    r = run("show", "a" * 120 + ".py")
    assert r.exit_code == 1 and "a" * 120 in r.stderr  # FT#8: piped stderr is not folded at 80


def test_restore_inside_claude_dir_says_nothing_written(env, monkeypatch) -> None:
    work, _ = env
    claude = work.parent / "claude"
    monkeypatch.chdir(claude)
    r = run("restore", "/proj/src/gone.py")
    assert r.exit_code == 3
    assert r.stdout.strip().splitlines()[-1] == (
        "nothing written (output folder is inside the claude dir)"
    )
    assert not (claude / "unrm-restored").exists()


def test_restore_exists_only_says_nothing_written(env, tmp_path) -> None:
    _, eng = env
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "keep.txt").write_bytes(b"mine")
    p = paths.canon((proj / "keep.txt").as_posix()) or ""  # engine key
    eng.index.files[p] = record(p, [ver(p, b"theirs")], DiskStatus.CHANGED)
    r = run("restore", p, "--in-place", "--project", str(proj))
    assert r.exit_code == 1
    assert r.stdout.strip().splitlines()[-1] == "nothing written (exists; --force to overwrite)"


def _epilog_lines(out: str, epilog: str) -> list[str]:
    return [line.strip() for line in out[out.index(epilog[:20]) :].splitlines()]


@pytest.mark.parametrize("width", [60, 80, 120])
@pytest.mark.parametrize("args", [["--help"], ["restore", "--help"]])
def test_help_epilog_wraps_greedily(env, monkeypatch, width: int, args: list[str]) -> None:
    """Typer's Rich help keeps hard newlines, so a paragraph must reflow on its own (FT#12)."""
    monkeypatch.setenv("COLUMNS", str(width))
    epilog = cli.RESTORE_EPILOG if args[0] == "restore" else cli.EPILOG
    lines = _epilog_lines(_plain(run(*args).stdout), epilog)
    for cur, nxt in pairwise(lines):
        if cur and nxt:  # a break inside a paragraph only where the next word did not fit
            # panel padding takes 2 columns; Rich on Windows keeps one more back
            assert len(cur) + 1 + len(nxt.split()[0]) > width - 3, (cur, nxt)
    assert all("\n" not in p for p in cli.EPILOG.split("\n\n") + cli.RESTORE_EPILOG.split("\n\n"))
