from __future__ import annotations

import errno
import os
import stat
import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from unrm.cli import safety
from unrm.cli.safety import Action, apply_plan, plan_restore, render_partial, safe_target
from unrm.engine.api import Quality, Source

from .fakes import ver

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlinks/modes")
yes = lambda item: True  # noqa: E731
no = lambda item: False  # noqa: E731

PREFIXES = ["", "/", "..", "../", "/../", "C:\\", "C:\\..\\", "C:", "\\\\host\\share\\",
            "\\\\?\\C:\\", "\\\\?\\UNC\\h\\s\\", "//?/", "./", "~/", "/proc/self/"]  # fmt: skip
TRICKY = './\\:.. \x00a%*?<>|"Cé\u0301ß'
paths = st.builds(
    lambda pre, body: pre + body,
    st.sampled_from(PREFIXES),
    st.text(
        alphabet=st.one_of(st.sampled_from(list(TRICKY)), st.characters()),
        max_size=300,
    ),
)


def _strictly_inside(p: Path, root: Path) -> bool:
    rp, rr = os.path.realpath(p), os.path.realpath(root)
    return rp != rr and os.path.commonpath([rp, rr]) == rr


@pytest.fixture(scope="module")
def prop_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("root")


@settings(max_examples=600, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(p=paths)
def test_safe_target_always_inside_root(prop_root: Path, p: str) -> None:
    t = safe_target(prop_root, p)
    if t is None:
        return
    assert _strictly_inside(t, prop_root)
    rel = t.relative_to(prop_root).parts
    assert all(len(c.encode()) <= 255 and c not in ("", ".", "..") for c in rel)
    assert not any(ch in c for c in rel for ch in '\x00:<>"|?*\\')


@settings(max_examples=200, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(p=paths)
def test_plan_never_targets_claude_dir(tmp_path: Path, p: str) -> None:
    claude = tmp_path / "claude"
    for kwargs in ({"to": claude}, {"to": tmp_path}, {"in_place": True, "project": tmp_path}):
        plan = plan_restore([ver(p)], claude_dir=claude, **kwargs)
        for it in plan.items:
            if it.action in safety.WRITES:
                assert _strictly_inside(it.target, plan.root)
                assert not safety._at_or_under(it.target, claude)


@pytest.mark.parametrize(
    ("orig", "rel"),
    [
        ("/home/u/a.py", "home/u/a.py"),
        ("C:/x/y.txt", "C/x/y.txt"),
        ("C:\\x\\y.txt", "C/x/y.txt"),
        ("\\\\host\\share\\d\\f", "UNC/host/share/d/f"),
        ("\\\\?\\C:\\x", "C/x"),
        ("/p/CON.txt", "p/%43ON.txt"),
        ("/p/a:b?.txt", "p/a%3Ab%3F.txt"),
        ("/p/trail. ", "p/trail%2E%20"),
        ("/p/tab\there", "p/tab%09here"),
    ],
)
def test_safe_target_mapping(tmp_path: Path, orig: str, rel: str) -> None:
    assert safe_target(tmp_path, orig) == tmp_path / rel


@pytest.mark.parametrize(
    "bad", ["", "/a/\x00b", "/a/../b", "..", "/", "C:\\..\\x", "/" + "x" * 256, "/a/\udcff"]
)
def test_safe_target_rejects(tmp_path: Path, bad: str) -> None:
    assert safe_target(tmp_path, bad) is None


# --- symlinks -----------------------------------------------------------------


@posix_only
def test_symlink_inside_root_refused(tmp_path: Path) -> None:
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "home").symlink_to(outside)
    assert safe_target(root, "/home/x.txt") is None
    plan = plan_restore([ver("/home/x.txt")], claude_dir=tmp_path / "c", to=root)
    assert plan.items[0].action == Action.SKIP_UNSAFE
    apply_plan(plan, confirm=yes)
    assert list(outside.iterdir()) == []


@posix_only
@pytest.mark.parametrize("dir_fd", [True, False])
def test_symlink_planted_after_planning_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dir_fd: bool
) -> None:
    monkeypatch.setattr(safety, "_HAS_DIR_FD", dir_fd)
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    plan = plan_restore([ver("/a/b/x.txt"), ver("/a/f.txt")], claude_dir=tmp_path / "c", to=root)
    assert [i.action for i in plan.items] == [Action.CREATE, Action.CREATE]
    (root / "a").symlink_to(outside)  # race: attacker swaps in a link
    res = apply_plan(plan, confirm=yes)
    assert all(r.error for r in res)
    assert list(outside.iterdir()) == []


@posix_only
@pytest.mark.parametrize("dir_fd", [True, False])
def test_final_component_symlink_not_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dir_fd: bool
) -> None:
    monkeypatch.setattr(safety, "_HAS_DIR_FD", dir_fd)
    root = tmp_path / "root"
    (root / "a").mkdir(parents=True)
    victim = tmp_path / "victim"
    victim.write_bytes(b"keep")
    plan = plan_restore([ver("/a/x")], claude_dir=tmp_path / "c", to=root)
    (root / "a" / "x").symlink_to(victim)
    res = apply_plan(plan, confirm=yes)
    assert res[0].error
    assert victim.read_bytes() == b"keep"


# --- modes --------------------------------------------------------------------


def test_default_root_fresh_and_dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    plan = plan_restore([ver("/p/a.txt")], claude_dir=tmp_path / "c", now="20261211-101010")
    assert plan.root == tmp_path / "unrm-restored" / "20261211-101010"
    assert plan.fresh
    assert not (tmp_path / "unrm-restored").exists()  # planning (dry-run) writes nothing
    apply_plan(plan, confirm=yes)
    assert (plan.root / "p" / "a.txt").read_bytes() == b"hello\n"
    again = plan_restore([ver("/p/a.txt")], claude_dir=tmp_path / "c", now="20261211-101010")
    assert again.root.name == "20261211-101010-2"  # never reuses an existing folder


def test_same_second_plans_both_apply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    kw = {"claude_dir": tmp_path / "c", "now": "20261211-101010"}
    p1 = plan_restore([ver("/p/a.txt")], **kw)
    p2 = plan_restore([ver("/p/a.txt")], **kw)
    assert p1.root == p2.root
    assert p1.stamp == "20261211-101010"
    r1 = apply_plan(p1, confirm=yes)
    r2 = apply_plan(p2, confirm=yes)
    assert not r1[0].error and not r2[0].error
    assert p2.root.name == "20261211-101010-2" and p2.root != p1.root
    assert r2[0].target == p2.root / "p" / "a.txt"
    assert r2[0].target.read_bytes() == b"hello\n"
    assert (p1.root / "p" / "a.txt").read_bytes() == b"hello\n"
    assert (
        plan_restore([ver("/p/a.txt")], claude_dir=tmp_path / "c", to=tmp_path / "o").stamp is None
    )


def test_fresh_root_created_during_planning_moves_to_next(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another restore creates <ts> between our free-name check and the end of planning."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "unrm-restored" / "20261211-101010").mkdir(parents=True)
    import unrm.cli.safety as safety_mod

    monkeypatch.setattr(safety_mod.os.path, "lexists", lambda p: False)  # check ran too early
    plan = plan_restore([ver("/p/a.txt")], claude_dir=tmp_path / "c", now="20261211-101010")
    monkeypatch.undo()
    monkeypatch.chdir(tmp_path)
    res = apply_plan(plan, confirm=yes)
    assert not res[0].error, res[0].error
    assert plan.root.name == "20261211-101010-2"
    assert res[0].target.read_bytes() == b"hello\n"


@pytest.mark.parametrize("squat", ["dir", pytest.param("symlink", marks=posix_only)])
def test_fresh_root_taken_meanwhile_moves_to_next(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, squat: str
) -> None:
    monkeypatch.chdir(tmp_path)
    plan = plan_restore([ver("/p/a.txt")], claude_dir=tmp_path / "c", now="x")
    planned = plan.root
    elsewhere = tmp_path / "elsewhere"
    if squat == "dir":
        planned.mkdir(parents=True)
    else:
        elsewhere.mkdir()
        planned.parent.mkdir()
        planned.symlink_to(elsewhere)
    res = apply_plan(plan, confirm=yes)
    assert not res[0].error
    assert plan.root.name == "x-2"
    assert res[0].target == plan.root / "p" / "a.txt"
    assert res[0].target.read_bytes() == b"hello\n"
    assert list(planned.iterdir() if squat == "dir" else elsewhere.iterdir()) == []


def test_fresh_root_parent_turned_file_fails_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    plan = plan_restore([ver("/p/a.txt")], claude_dir=tmp_path / "c", now="x")
    (tmp_path / "unrm-restored").write_bytes(b"")
    res = apply_plan(plan, confirm=yes)
    assert res[0].error
    assert plan.root.name == "x"  # a plain file in the way fails once; no walk to -99


def test_claude_dir_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    claude = tmp_path / "claude"
    claude.mkdir()
    plan = plan_restore([ver("/x")], claude_dir=claude, to=claude / "out")
    assert plan.items[0].action == Action.SKIP_CLAUDE_DIR
    plan = plan_restore(
        [ver(str(claude / "settings.json"))], claude_dir=claude, in_place=True, project=tmp_path
    )
    assert plan.items[0].action == Action.SKIP_CLAUDE_DIR
    apply_plan(plan, confirm=yes)
    assert list(claude.iterdir()) == []


def _alias(tmp_path: Path, variant: str) -> tuple[Path, Path]:
    """A fake claude dir under an NFC "café" folder, plus a log path that spells it differently."""
    claude = tmp_path / "café" / ".claude"
    (claude / "projects").mkdir(parents=True)
    (claude / "keep").write_bytes(b"k")
    alias = claude.with_name(".CLAUDE") if variant == "case" else tmp_path / "café" / ".claude"
    if not alias.exists():
        pytest.skip("this filesystem tells the two names apart")
    # the "new" level must never be created inside the claude dir
    return claude, alias / "projects" / "new" / "evil.jsonl"


def _tree(d: Path) -> list[str]:
    return sorted(str(p.relative_to(d)) for p in d.rglob("*"))


@pytest.mark.parametrize("variant", ["case", "nfd"])
def test_in_place_claude_dir_alias_refused(tmp_path: Path, variant: str) -> None:
    claude, evil = _alias(tmp_path, variant)
    if variant == "case" and not safety._FOLD_CASE:
        pytest.skip("case is only folded at plan time on darwin/win32")
    before = _tree(claude)
    plan = plan_restore([ver(str(evil))], claude_dir=claude, in_place=True, project=tmp_path)
    assert plan.items[0].action == Action.SKIP_CLAUDE_DIR
    apply_plan(plan, confirm=yes)
    assert _tree(claude) == before


@posix_only
@pytest.mark.parametrize("dir_fd", [True, False])
@pytest.mark.parametrize("variant", ["case", "nfd"])
def test_apply_refuses_claude_dir_alias_by_inode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dir_fd: bool, variant: str
) -> None:
    claude, evil = _alias(tmp_path, variant)
    before = _tree(claude)
    monkeypatch.setattr(safety, "_HAS_DIR_FD", dir_fd)
    # only the inode check is left
    monkeypatch.setattr(safety, "_at_or_under", lambda path, top: False)
    plan = plan_restore([ver(str(evil))], claude_dir=claude, in_place=True, project=tmp_path)
    assert plan.items[0].action == Action.CREATE
    res = apply_plan(plan, confirm=yes)
    assert res[0].error and "claude dir" in res[0].error
    # unchanged tree: not even the missing intermediate folder was created
    assert _tree(claude) == before


def test_in_place(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "exists.txt").write_bytes(b"mine")
    vs = [
        ver(str(proj / "new" / "a.txt")),
        ver(str(proj / "exists.txt")),
        ver(str(tmp_path / "elsewhere.txt")),
        ver(str(proj / "p.txt"), b"x\n", quality=Quality.PARTIAL, known_lines=((1, 1),)),
        ver("relative.txt"),
        ver(str(proj / "CON")),  # would need escaping -> not in place
    ]
    plan = plan_restore(vs, claude_dir=tmp_path / "c", in_place=True, project=proj)
    assert [i.action for i in plan.items] == [
        Action.CREATE,
        Action.SKIP_EXISTS,
        Action.SKIP_UNSAFE,
        Action.SKIP_PARTIAL_IN_PLACE,
        Action.SKIP_UNSAFE,
        Action.SKIP_UNSAFE,
    ]
    apply_plan(plan, confirm=yes)
    assert (proj / "new" / "a.txt").read_bytes() == b"hello\n"
    assert (proj / "exists.txt").read_bytes() == b"mine"
    assert not (tmp_path / "elsewhere.txt").exists()
    with pytest.raises(ValueError):
        plan_restore(vs, claude_dir=tmp_path / "c", in_place=True)


@pytest.mark.parametrize("exc", ["enospc", "interrupt"])
@pytest.mark.parametrize("dir_fd", [pytest.param(True, marks=posix_only), False])
@pytest.mark.parametrize("mode", ["in_place", "default"])
def test_write_failure_leaves_no_final_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, dir_fd: bool, exc: str
) -> None:
    monkeypatch.setattr(safety, "_HAS_DIR_FD", dir_fd)
    data = b"0123456789" * 100
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.chdir(tmp_path)

    def plan() -> safety.RestorePlan:
        if mode == "in_place":
            return plan_restore(
                [ver(str(proj / "new" / "a.txt"), data)],
                claude_dir=tmp_path / "c",
                in_place=True,
                project=proj,
            )
        return plan_restore(
            [ver("/new/a.txt", data)], claude_dir=tmp_path / "c", now="20260101-000000"
        )

    first = plan()
    real_write = os.write
    calls: list[int] = []

    def flaky(fd: int, buf: bytes | memoryview) -> int:
        calls.append(1)
        if len(calls) == 1:
            return real_write(fd, bytes(buf)[: len(buf) // 2])
        if exc == "interrupt":
            raise KeyboardInterrupt
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    with monkeypatch.context() as m:
        m.setattr(os, "write", flaky)
        if exc == "interrupt":
            with pytest.raises(KeyboardInterrupt):
                apply_plan(first, confirm=yes)
        else:
            res = apply_plan(first, confirm=yes)
            assert res[0].error and os.strerror(errno.ENOSPC) in res[0].error
    assert not os.path.lexists(first.items[0].target)
    assert list(first.root.rglob(".unrm-tmp-*")) == []

    second = plan()
    assert second.items[0].action == Action.CREATE
    if mode == "default":
        assert second.root != first.root
    res = apply_plan(second, confirm=yes)
    assert res[0].error is None
    assert second.items[0].target.read_bytes() == data


@posix_only
@pytest.mark.parametrize("dir_fd", [True, False])
def test_failed_overwrite_leaves_no_tmp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dir_fd: bool
) -> None:
    monkeypatch.setattr(safety, "_HAS_DIR_FD", dir_fd)
    proj = tmp_path / "proj"
    proj.mkdir()
    f = proj / "f.sh"
    f.write_bytes(b"old bytes")
    plan = plan_restore(
        [ver(str(f), b"new")], claude_dir=tmp_path / "c", in_place=True, project=proj, force=True
    )
    assert plan.items[0].action == Action.OVERWRITE

    def boom(fd: int, buf: bytes | memoryview) -> int:
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    with monkeypatch.context() as m:
        m.setattr(os, "write", boom)
        res = apply_plan(plan, confirm=yes)
    assert res[0].error
    assert f.read_bytes() == b"old bytes"
    assert list(proj.glob(".unrm-tmp-*")) == []


@posix_only
@pytest.mark.parametrize("dir_fd", [True, False])
@pytest.mark.parametrize("changed", [False, True])
def test_failed_overwrite_drops_twin_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dir_fd: bool, changed: bool
) -> None:
    monkeypatch.setattr(safety, "_HAS_DIR_FD", dir_fd)
    proj = tmp_path / "proj"
    proj.mkdir()
    f = proj / "f.sh"
    f.write_bytes(b"old bytes")
    ino = f.stat().st_ino
    plan = plan_restore(
        [ver(str(f), b"new")], claude_dir=tmp_path / "c", in_place=True, project=proj, force=True
    )
    before = sorted(p.name for p in proj.iterdir())

    def boom(fd: int, buf: bytes) -> None:
        if changed:  # someone replaces the target mid-restore: the backup holds the old inode
            f.unlink()
            f.write_bytes(b"someone else")
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(safety, "_write_all", boom)
    res = apply_plan(plan, confirm=yes)
    assert os.strerror(errno.ENOSPC) in (res[0].error or "")
    baks = list(proj.glob("f.sh.unrm-bak-*"))
    if changed:
        assert f.read_bytes() == b"someone else"
        assert [b.read_bytes() for b in baks] == [b"old bytes"]
    else:
        assert sorted(p.name for p in proj.iterdir()) == before
        assert f.read_bytes() == b"old bytes"
        assert f.stat().st_ino == ino


@posix_only
@pytest.mark.parametrize("dir_fd", [True, False])
def test_failed_overwrite_race_keeps_old_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dir_fd: bool
) -> None:
    """The target is replaced right after the backup name is unlinked: the old bytes must
    still exist under the backup name (re-created from the fd held before the unlink)."""
    monkeypatch.setattr(safety, "_HAS_DIR_FD", dir_fd)
    proj = tmp_path / "proj"
    proj.mkdir()
    f = proj / "f.sh"
    f.write_bytes(b"old bytes")
    plan = plan_restore(
        [ver(str(f), b"new")], claude_dir=tmp_path / "c", in_place=True, project=proj, force=True
    )

    real_write_all = safety._write_all

    def boom(fd: int, buf: bytes) -> None:
        if swapped:  # the re-created backup must write for real
            return real_write_all(fd, buf)
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    real_unlink = os.unlink
    swapped: list[int] = []

    def unlink_then_swap(path: str, *a: object, **kw: object) -> None:
        real_unlink(path, *a, **kw)  # type: ignore[arg-type]
        if ".unrm-bak-" in str(path) and not swapped:
            swapped.append(1)
            real_unlink(f)
            f.write_bytes(b"someone else")

    monkeypatch.setattr(safety, "_write_all", boom)
    monkeypatch.setattr(os, "unlink", unlink_then_swap)
    res = apply_plan(plan, confirm=yes)
    monkeypatch.undo()
    assert swapped
    assert os.strerror(errno.ENOSPC) in (res[0].error or "")
    assert "kept as f.sh.unrm-bak-" in (res[0].error or "")
    assert f.read_bytes() == b"someone else"
    assert [b.read_bytes() for b in proj.glob("f.sh.unrm-bak-*")] == [b"old bytes"]
    assert list(proj.glob(".unrm-tmp-*")) == []


@posix_only
@pytest.mark.parametrize("err", [errno.EPERM, errno.ENOTSUP, errno.EXDEV])
def test_overwrite_without_hardlinks_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, err: int
) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    f = proj / "f.sh"
    f.write_bytes(b"old bytes")
    plan = plan_restore(
        [ver(str(f), b"new")], claude_dir=tmp_path / "c", in_place=True, project=proj, force=True
    )
    assert plan.items[0].action == Action.OVERWRITE

    def no_link(*args: object, **kwargs: object) -> None:
        raise OSError(err, os.strerror(err))

    monkeypatch.setattr(os, "link", no_link)
    res = apply_plan(plan, confirm=yes)
    assert res[0].error
    for word in ("no hard links", "exFAT", "--to"):
        assert word in res[0].error
    assert f.read_bytes() == b"old bytes"
    assert sorted(p.name for p in proj.iterdir()) == ["f.sh"]


@pytest.mark.parametrize("no_links", [False, True])
def test_create_never_replaces_and_survives_no_hardlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_links: bool
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    plan = plan_restore([ver("/a.txt"), ver("/b.txt")], claude_dir=tmp_path / "c", to=root)
    assert [i.action for i in plan.items] == [Action.CREATE, Action.CREATE]
    (root / "a.txt").write_bytes(b"mine")
    if no_links:

        def no_link(*args: object, **kwargs: object) -> None:
            raise OSError(errno.EPERM, os.strerror(errno.EPERM))

        monkeypatch.setattr(os, "link", no_link)
    res = apply_plan(plan, confirm=yes)
    assert res[0].error and res[0].error.startswith("FileExistsError")
    assert (root / "a.txt").read_bytes() == b"mine"
    assert res[1].error is None
    assert (root / "b.txt").read_bytes() == b"hello\n"
    assert list(root.glob(".unrm-tmp-*")) == []


@posix_only
@pytest.mark.parametrize("dir_fd", [True, False])
def test_overwrite_keeps_backup_and_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dir_fd: bool
) -> None:
    monkeypatch.setattr(safety, "_HAS_DIR_FD", dir_fd)
    proj = tmp_path / "proj"
    proj.mkdir()
    f = proj / "f.sh"
    f.write_bytes(b"old bytes")
    f.chmod(0o751)
    plan = plan_restore(
        [ver(str(f), b"new")], claude_dir=tmp_path / "c", in_place=True, project=proj, force=True
    )
    assert plan.items[0].action == Action.OVERWRITE
    declined = apply_plan(plan, confirm=no)
    assert declined[0].action == Action.SKIP_EXISTS and f.read_bytes() == b"old bytes"
    res = apply_plan(plan, confirm=yes)
    assert res[0].error is None
    assert f.read_bytes() == b"new"
    assert stat.S_IMODE(f.stat().st_mode) == 0o751
    baks = list(proj.glob("f.sh.unrm-bak-*"))
    assert len(baks) == 1 and baks[0].read_bytes() == b"old bytes"
    assert sorted(p.name for p in proj.iterdir()) == sorted(["f.sh", baks[0].name])


def test_existing_without_force_skips(tmp_path: Path) -> None:
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "a").write_bytes(b"x")
    plan = plan_restore([ver("/p/a")], claude_dir=tmp_path / "c", to=tmp_path)
    assert plan.items[0].action == Action.SKIP_EXISTS


def test_collisions_get_dup_suffix(tmp_path: Path) -> None:
    vs = [ver("/p/a.txt", b"1"), ver("/p/a.txt", b"2"), ver("/p/d", b"file"), ver("/p/d/x", b"3")]
    if sys.platform in ("darwin", "win32"):
        vs.append(ver("/p/A.TXT", b"4"))
    plan = plan_restore(vs, claude_dir=tmp_path / "c", to=tmp_path / "out")
    names = [i.target.relative_to(plan.root).as_posix() for i in plan.items]
    assert names[:4] == ["p/a.txt", "p/a.txt.unrm-dup1", "p/d.unrm-dup1", "p/d/x"]
    if len(vs) == 5:
        assert names[4] == "p/A.TXT.unrm-dup2"
    res = apply_plan(plan, confirm=yes)
    assert all(r.error is None and r.action == Action.CREATE for r in res)


def test_nfc_collision(tmp_path: Path) -> None:
    plan = plan_restore(
        [ver("/p/caf\u00e9"), ver("/p/cafe\u0301")], claude_dir=tmp_path / "c", to=tmp_path / "o"
    )
    if sys.platform in ("darwin", "win32"):
        assert plan.items[1].target.name.endswith(".unrm-dup1")


def test_partial_suffix_and_markers(tmp_path: Path) -> None:
    v = ver(
        "/p/big.txt",
        b"two\nfive",
        quality=Quality.PARTIAL,
        source=Source.READ_PARTIAL,
        known_lines=((2, 2), (5, 5)),
    )
    plan = plan_restore([v], claude_dir=tmp_path / "c", to=tmp_path / "o")
    assert plan.items[0].partial and plan.items[0].target.name == "big.txt.unrm-partial"
    apply_plan(plan, confirm=yes)
    assert plan.items[0].target.read_text(encoding="utf-8") == (
        "⟪unrm: lines 1–1 unknown⟫\ntwo\n⟪unrm: lines 3–4 unknown⟫\nfive\n"
    )
    bad = ver("/x", b"a\nb\n", quality=Quality.PARTIAL, known_lines=((1, 1),))
    assert render_partial(bad).startswith("⟪unrm: partial".encode())


def test_no_content_and_unknown(tmp_path: Path) -> None:
    vs = [ver("/p/a", None), ver("/p/b", None, quality=Quality.UNKNOWN)]
    plan = plan_restore(vs, claude_dir=tmp_path / "c", to=tmp_path / "o")
    assert {i.action for i in plan.items} == {Action.SKIP_NO_CONTENT}
    apply_plan(plan, confirm=yes)
    assert not (tmp_path / "o").exists()


def test_with_content_uses_api(monkeypatch: pytest.MonkeyPatch) -> None:
    from unrm.engine import api

    from .fakes import record

    v = ver("/p/a", None)
    rec = record("/p/a", [v])
    monkeypatch.setattr(api, "content", lambda r, x: b"loaded")
    assert safety.with_content(rec, v).content == b"loaded"


@posix_only
def test_fresh_root_parent_symlink_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tmp_path / "unrm-restored").symlink_to(elsewhere)
    plan = plan_restore([ver("/p/a")], claude_dir=tmp_path / "c", now="t")
    assert apply_plan(plan, confirm=yes)[0].error
    assert list(elsewhere.iterdir()) == []


# --- RT-13: the --to root itself ---------------------------------------------------


@posix_only
@pytest.mark.parametrize("dir_fd", [True, False])
@pytest.mark.parametrize("existed", [True, False])
def test_apply_refuses_swapped_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dir_fd: bool, existed: bool
) -> None:
    monkeypatch.setattr(safety, "_HAS_DIR_FD", dir_fd)
    root, victim = tmp_path / "out3", tmp_path / "victim"
    victim.mkdir()
    if existed:
        root.mkdir()
    plan = plan_restore([ver("/x3.txt")], claude_dir=tmp_path / "c", to=root)
    if existed:
        root.rmdir()
    root.symlink_to(victim)  # race between plan and apply
    res = apply_plan(plan, confirm=yes)
    assert res[0].error and "output folder" in res[0].error
    assert list(victim.iterdir()) == []


@posix_only
def test_apply_refuses_replaced_root_dir(tmp_path: Path) -> None:
    root = tmp_path / "out"
    root.mkdir()
    plan = plan_restore([ver("/x.txt")], claude_dir=tmp_path / "c", to=root)
    root.rename(tmp_path / "moved")
    root.mkdir()  # a different directory under the same name
    res = apply_plan(plan, confirm=yes)
    assert res[0].error and "changed since planning" in res[0].error
    assert list(root.iterdir()) == []


def test_to_root_created_and_reused(tmp_path: Path) -> None:
    root = tmp_path / "a" / "out"
    plan = plan_restore([ver("/x.txt")], claude_dir=tmp_path / "c", to=root)
    assert plan.root_id is None
    assert not apply_plan(plan, confirm=yes)[0].error
    plan = plan_restore([ver("/y.txt")], claude_dir=tmp_path / "c", to=root)
    assert plan.root_id is not None
    assert not apply_plan(plan, confirm=yes)[0].error
    assert sorted(p.name for p in root.iterdir()) == ["x.txt", "y.txt"]


# --- M1 ---------------------------------------------------------------------------


def test_skip_partials(tmp_path: Path) -> None:
    v = ver("/p.txt", b"a\n", quality=Quality.PARTIAL, known_lines=((1, 1),))
    plan = plan_restore([v, ver("/e.txt")], claude_dir=tmp_path / "c", to=tmp_path / "o")
    got = safety.skip_partials(plan.items)
    assert [i.action for i in got] == [Action.SKIP_PARTIAL, Action.CREATE]
    assert Action.SKIP_PARTIAL.value == "skip: partial (use --yes-partial)"


# --- RT-07: display strings ---------------------------------------------------------

_FORBIDDEN = {*map(chr, range(0x20)), *map(chr, range(0x7F, 0xA0)), "؜", "‎",
              "‏", *map(chr, range(0x202A, 0x202F)), *map(chr, range(0x2066, 0x206A)),
              *map(chr, range(0x200B, 0x2010)), *map(chr, range(0x2060, 0x2065)), "\ufeff",
              "\u180e", "\u2028", "\u2029", "\U000e0001",
              *map(chr, range(0xE0020, 0xE0080))}  # fmt: skip


@settings(max_examples=500)
@given(s=st.text(alphabet=st.one_of(st.sampled_from(sorted(_FORBIDDEN)), st.characters())))
def test_clean_removes_control_and_bidi(s: str) -> None:
    import unicodedata

    from unrm.cli.text import clean, clean_text

    def bad(c: str) -> bool:
        return c in _FORBIDDEN or unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp")

    assert not any(map(bad, clean(s)))
    assert not any(bad(c) for c in clean_text(s) if c not in "\n\t")
    if not any(map(bad, s)):
        assert clean(s) == s


@settings(max_examples=200)
@given(
    s=st.text(
        alphabet=st.one_of(st.sampled_from(sorted(_FORBIDDEN | set("[]/:"))), st.characters())
    )
)
def test_rendered_table_has_no_raw_controls(s: str) -> None:
    import io

    from rich.console import Console
    from rich.table import Table

    from unrm.cli.commands import _e

    buf = io.StringIO()
    t = Table()
    t.add_column("p")
    t.add_row(_e(s))
    Console(file=buf, width=200, color_system=None).print(t)
    assert not (_FORBIDDEN - {"\n"}) & set(buf.getvalue())


@pytest.mark.parametrize("ch", ["\u200b", "\ufeff", "\u2060", "\u180e", "\u2028", "\u2029"])
def test_clean_makes_invisible_chars_visible(ch: str) -> None:
    from unrm.cli.text import clean, clean_text

    assert clean(f"/x/a{ch}b") == f"/x/a\\u{ord(ch):04x}b"
    assert ch not in clean_text(f"a{ch}b\n")


def test_clean_tag_chars() -> None:
    from unrm.cli.text import clean

    assert clean("a\U000e0041b") == "a\\U000e0041b"


def test_same_second_default_roots_get_suffix(tmp_path, monkeypatch) -> None:
    from unrm.cli import safety

    monkeypatch.chdir(tmp_path)
    (tmp_path / "unrm-restored" / "20260101-000000").mkdir(parents=True)
    plan = safety.plan_restore([], claude_dir=tmp_path / ".claude", now="20260101-000000")
    assert plan.root.name == "20260101-000000-2"


# --- RT-24: a missing --to whose parent is swapped between plan and apply --------------


@posix_only
@pytest.mark.parametrize("dir_fd", [True, False])
@pytest.mark.parametrize("into", ["claude", "victim"])
def test_apply_refuses_parent_swapped_into_claude_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dir_fd: bool, into: str
) -> None:
    monkeypatch.setattr(safety, "_HAS_DIR_FD", dir_fd)
    r, claude, victim = tmp_path / "R", tmp_path / "R" / ".claude", tmp_path / "victim"
    claude.mkdir(parents=True)
    victim.mkdir()
    (claude / "keep").write_text("k")
    plan = plan_restore([ver("/x.txt")], claude_dir=claude, to=r / "a" / "out")
    (r / "a").symlink_to(claude if into == "claude" else victim)
    res = apply_plan(plan, confirm=yes)
    assert res[0].error and "output folder" in res[0].error
    assert sorted(p.name for p in claude.iterdir()) == ["keep"]
    assert list(victim.iterdir()) == []


@posix_only
@pytest.mark.parametrize("dir_fd", [True, False])
def test_apply_refuses_root_under_claude_dir_by_inode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dir_fd: bool
) -> None:
    monkeypatch.setattr(safety, "_HAS_DIR_FD", dir_fd)
    r, claude = tmp_path / "R", tmp_path / "claude-later"
    r.mkdir()
    plan = plan_restore([ver("/x.txt")], claude_dir=claude, to=r / "new" / "out")
    claude.symlink_to(r)  # the claude dir now *is* R: nothing may be created below it
    res = apply_plan(plan, confirm=yes)
    assert res[0].error and "claude dir" in res[0].error
    assert list(r.iterdir()) == []


@posix_only
def test_missing_to_under_symlinked_ancestor_still_works(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    plan = plan_restore(
        [ver("/x.txt")], claude_dir=tmp_path / "c", to=tmp_path / "link" / "n" / "o"
    )
    assert not apply_plan(plan, confirm=yes)[0].error
    assert (real / "n" / "o" / "x.txt").read_bytes() == b"hello\n"


def test_file_in_the_way_reports_blocker(tmp_path: Path) -> None:
    """RT-38: name the file that blocks a needed folder, and the real target."""
    root = tmp_path / "out"
    (root / "proj").mkdir(parents=True)
    (root / "proj" / "sub").write_bytes(b"x")
    plan = plan_restore([ver("/proj/sub/a.py")], claude_dir=tmp_path / "c", to=root)
    (item,) = plan.items
    assert item.action == Action.SKIP_UNSAFE
    assert item.target == root / "proj" / "sub" / "a.py"
    assert item.reason == f"a file is in the way at {root / 'proj' / 'sub'}"
    apply_plan(plan, confirm=yes)
    assert (root / "proj" / "sub").read_bytes() == b"x"
