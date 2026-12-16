"""Fix-plan 15/16: user path args match log keys (canon, realpath, $PWD); --glob/suffix rules."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.fixturegen import Tree
from unrm.cli.commands import app
from unrm.engine import paths

from .fakes import FakeEngine, record, sample_index, ver

runner = CliRunner()
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlinks and $PWD")


def run(*args: str):
    return runner.invoke(app, list(args))


def paths_of(r) -> list[str]:
    d = json.loads(r.stdout)
    return sorted(i["path"] for i in d.get("items", d.get("files", [])))


# --- 15: a project reached through a symlinked folder --------------------------


@pytest.fixture
def linked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Logs use the logical path of a symlinked folder; the shell is in it ($PWD), so
    os.getcwd() is the physical folder. On macOS tmp_path is also under /private/var."""
    t = Tree(tmp_path / "t")
    real = t.disk / "real"
    (real / "src").mkdir(parents=True)
    link = t.disk / "link"
    link.symlink_to(real, target_is_directory=True)
    s = t.session(cwd=str(link))
    for name in ("x", "src/a.py", "src/b.py", "mysrc/c.py"):
        s.write(name, name + "\n")
    o = t.session(cwd=str(t.disk / "other"))  # same names elsewhere: suffix fallback is ambiguous
    o.write("x", "ox\n")
    o.write("src/d.py", "d\n")
    t.finish()
    monkeypatch.setenv("UNRM_CLAUDE_DIR", str(t.claude))
    monkeypatch.chdir(link)
    monkeypatch.setenv("PWD", str(link))
    key = paths.canon(str(link))
    assert key is not None
    return t, key


@posix_only
@pytest.mark.parametrize(
    ("args", "want"),
    [
        (("restore", "x"), ["x"]),
        (("restore", "./x"), ["x"]),
        (("restore", "src"), ["src/a.py", "src/b.py"]),
        (("restore", "src/"), ["src/a.py", "src/b.py"]),
        (("restore", "src/*.py"), ["src/a.py", "src/b.py"]),
        (("restore", "x", "--project", "."), ["x"]),
        (("list", "--project", "."), ["mysrc/c.py", "src/a.py", "src/b.py", "x"]),
        (("list", "--glob", "./src"), ["src/a.py", "src/b.py"]),  # ./ anchors at the cwd
    ],
)
def test_symlinked_cwd_args_match(linked, args: tuple[str, ...], want: list[str]) -> None:
    _, key = linked
    extra = ("--dry-run",) if args[0] == "restore" else ()
    r = run(*args, *extra, "--json")
    assert r.exit_code == 0, r.output
    assert paths_of(r) == [f"{key}/{w}" for w in want]


@posix_only
def test_symlinked_cwd_absolute_show_and_in_place(linked) -> None:
    t, key = linked
    r = run("show", str(t.disk / "link" / "x"), "--json")  # as typed: /private/... on macOS
    assert r.exit_code == 0 and json.loads(r.stdout)["path"] == f"{key}/x"
    r = run("restore", "x", "--in-place", "--project", ".", "--dry-run", "--json")
    assert r.exit_code == 0, r.output
    (item,) = json.loads(r.stdout)["items"]
    assert item["action"] == "create" and Path(item["target"]) == t.disk / "real" / "x"


@posix_only
def test_stale_pwd_never_widens(linked, monkeypatch: pytest.MonkeyPatch) -> None:
    t, key = linked
    monkeypatch.setenv("PWD", str(t.disk / "other"))  # not the cwd: ignored
    r = run("restore", "x", "--dry-run", "--json")  # never other/x; the real cwd names link/x
    assert r.exit_code == 0 and paths_of(r) == [f"{key}/x"]
    r = run("restore", "x", "--in-place", "--project", ".", "--dry-run")
    assert r.exit_code == 1 and "--project" in r.stderr
    assert run("list", "--project", ".", "--json").exit_code == 1


# --- 13: a real path finds keys logged through a symlinked folder ---


@posix_only
@pytest.mark.parametrize(
    ("name", "want"),
    [("real/x", ["x"]), ("real/src", ["src/a.py", "src/b.py"])],  # x is deleted on disk
)
def test_real_path_matches_symlinked_key(linked, name: str, want: list[str]) -> None:
    t, key = linked
    r = run("restore", str(t.disk / name), "--dry-run", "--json")
    assert r.exit_code == 0, r.output
    assert paths_of(r) == [f"{key}/{w}" for w in want]


@posix_only
def test_real_path_show_and_from_physical_cwd(linked, monkeypatch: pytest.MonkeyPatch) -> None:
    t, key = linked
    r = run("show", str(t.disk / "real" / "x"), "--json")
    assert r.exit_code == 0, r.output
    assert json.loads(r.stdout)["path"] == f"{key}/x"
    monkeypatch.chdir(t.disk / "real")
    monkeypatch.setenv("PWD", str(t.disk / "real"))
    r = run("restore", "x", "--dry-run", "--json")  # not "2 files match x"
    assert r.exit_code == 0, r.output
    assert paths_of(r) == [f"{key}/x"]


@posix_only
def test_real_path_without_log_key(linked) -> None:
    t, _ = linked
    r = run("show", str(t.disk / "real" / "nope"))
    assert r.exit_code == 1 and "no file in the logs matches" in r.stderr


# --- 16: --glob and suffix rules (fake engine, unrelated cwd) ----------------

FILES = [
    "/w/proj/README.md",
    "/w/proj/docs/README.md",
    "/w/proj/deep/a/b/README.md",
    "/w/proj/READMEs/x.txt",
    "/w/proj/src/a.py",
    "/w/proj/src/lib/b.py",
    "/w/proj/mysrc/c.py",
    "/w/other/src/d.py",
    "/tmp/p/t.txt",
]
READMES = ["/w/proj/README.md", "/w/proj/deep/a/b/README.md", "/w/proj/docs/README.md"]


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeEngine:
    claude = tmp_path / "claude"
    claude.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.delenv("PWD", raising=False)
    monkeypatch.setenv("UNRM_CLAUDE_DIR", str(claude))
    index = sample_index(claude)
    index.files = {p: record(p, [ver(p, b"x\n")]) for p in FILES}
    return FakeEngine(index).install(monkeypatch)


@pytest.mark.parametrize(
    ("pattern", "want"),
    [
        ("README.md", READMES),  # no wildcard: an exact basename, at any depth
        ("*/README.md", READMES),
        ("**/README.md", READMES),
        ("docs/README.md", ["/w/proj/docs/README.md"]),
        ("deep/**/README.md", ["/w/proj/deep/a/b/README.md"]),
        ("deep/a/**/b/README.md", ["/w/proj/deep/a/b/README.md"]),  # "**/" = zero folders
        ("/w/proj/**/README.md", READMES),
        ("src", ["/w/other/src/d.py", "/w/proj/src/a.py", "/w/proj/src/lib/b.py"]),
        ("src/", ["/w/other/src/d.py", "/w/proj/src/a.py", "/w/proj/src/lib/b.py"]),
        ("src/*.py", ["/w/other/src/d.py", "/w/proj/src/a.py", "/w/proj/src/lib/b.py"]),
        ("/w/proj/src", ["/w/proj/src/a.py", "/w/proj/src/lib/b.py"]),
        ("READMEs", ["/w/proj/READMEs/x.txt"]),
        (
            "*.py",
            ["/w/other/src/d.py", "/w/proj/mysrc/c.py", "/w/proj/src/a.py", "/w/proj/src/lib/b.py"],
        ),
        ("/private/tmp/p/*.txt", ["/tmp/p/t.txt"]),
        ("./README.md", []),  # ./ anchors at the cwd, which has no logs
        ("ysrc", []),
        ("rc", []),
    ],
)
def test_glob_rules(fake, pattern: str, want: list[str]) -> None:
    r = run("list", "--glob", pattern, "--json")
    assert r.exit_code == (0 if want else 1), r.output
    assert paths_of(r) == want


@pytest.mark.parametrize("prefix", ["", "/w/proj/"])
def test_glob_many_globstars_fast(fake, prefix: str) -> None:
    # HANDOFF item 16: 20 "**/" used to mean 2**20 patterns per path
    t0 = time.perf_counter()
    r = run("list", "--glob", prefix + "**/" * 20 + "README.md", "--json")
    assert time.perf_counter() - t0 < 1
    assert r.exit_code == 0, r.output
    assert paths_of(r) == READMES


def test_glob_globstar_cap(fake) -> None:
    r = run("list", "--glob", "a/**/" * 7 + "x", "--json")
    assert r.exit_code == 2, r.output
    d = json.loads(r.stdout)
    assert d["code"] == 2
    assert "**/" in d["error"]
    assert run("list", "--glob", "a/**/" * 6 + "x", "--json").exit_code == 1  # the cap itself runs


@pytest.mark.parametrize(
    ("arg", "want"),
    [
        ("proj/src", ["/w/proj/src/a.py", "/w/proj/src/lib/b.py"]),  # a folder suffix
        ("lib/", ["/w/proj/src/lib/b.py"]),
        ("mysrc", ["/w/proj/mysrc/c.py"]),  # never "src"
        ("deep", ["/w/proj/deep/a/b/README.md"]),
        ("c.py", ["/w/proj/mysrc/c.py"]),
        ("/private/tmp/p/t.txt", ["/tmp/p/t.txt"]),
    ],
)
def test_restore_suffix_rules(fake, arg: str, want: list[str]) -> None:
    r = run("restore", arg, "--dry-run", "--json")
    assert r.exit_code == 0, r.output
    assert paths_of(r) == want


@pytest.mark.parametrize("arg", ["src", "README.md"])
def test_restore_suffix_ambiguous(fake, arg: str) -> None:
    r = run("restore", arg, "--dry-run")
    assert r.exit_code == 1 and "files match" in r.stderr


@pytest.mark.parametrize(
    ("arg", "hint"),
    [
        ("nope.py", "'*nope.py'"),
        ("./nope.py", "'*nope.py'"),
        ("old/src/", "src"),
        ("/x/y/README.md", "README.md"),
        ("zz/*.py", "'zz/*.py'"),
        ("/zz/*.py", "'*.py'"),
    ],
)
def test_no_match_hint(fake, arg: str, hint: str) -> None:
    r = run("restore", arg, "--dry-run")
    assert r.exit_code == 1
    assert f"try: unrm list --glob {hint}" in " ".join(r.stderr.split())


def test_hint_finds_files(fake) -> None:
    for arg, hint in (("old/src/", "src"), ("/x/y/README.md", "README.md"), ("/zz/*.py", "*.py")):
        assert run("restore", arg, "--dry-run").exit_code == 1
        assert run("list", "--glob", hint, "--json").exit_code == 0


def test_project_case_follows_engine(fake) -> None:
    r = run("list", "--project", "/W/PROJ/src", "--json")
    assert r.exit_code == (0 if paths.FOLD else 1)


@posix_only
def test_real_path_resolves_only_candidates(fake, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    real = os.path.realpath

    def spy(p, *a, **k):
        seen.append(os.fspath(p))
        return real(p, *a, **k)

    monkeypatch.setattr(os.path, "realpath", spy)
    r = run("restore", "/nowhere/a.py", "--dry-run")
    assert r.exit_code == 1
    assert {p for p in seen if p.startswith("/w/")} == {"/w/proj/src/a.py"}
    seen.clear()
    r = run("restore", "/w/proj/src", "--dry-run", "--json")  # a direct match resolves no key
    assert r.exit_code == 0, r.output
    assert not [p for p in seen if p.startswith("/w/proj/src/")]


# --- RT-15: log keys that differ only by case ---


@pytest.mark.parametrize("fold", [True, False])
def test_case_merged_keys_warned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fold: bool
) -> None:
    monkeypatch.setattr(paths, "FOLD", fold)  # True = Linux logs read on macOS/Windows
    t = Tree(tmp_path / "t")
    s = t.session(cwd="/proj")  # POSIX keys on every host
    s.write("README", "upper\n")
    s.write("readme", "lower\n")
    t.finish()
    monkeypatch.setenv("UNRM_CLAUDE_DIR", str(t.claude))
    monkeypatch.chdir(tmp_path)

    r = run("doctor", "--json")
    assert r.exit_code == 0
    warned = [w for w in json.loads(r.stdout)["warnings"] if "differ only by case" in w]
    assert len(warned) == fold
    if fold:
        assert warned[0].startswith("1 file(s) ") and "Linux" in warned[0]
    assert ("differ only by case" in " ".join(run("doctor").stdout.split())) is fold

    r = run("restore", "/proj/readme", "--dry-run", "--json")
    assert r.exit_code == 0
    reason = json.loads(r.stdout)["items"][0]["reason"] or ""
    assert ("merged from 2 log spellings" in reason) is fold
