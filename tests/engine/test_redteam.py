"""Regression tests for docs/review/red-team.md (engine side). All data is synthetic."""

from __future__ import annotations

import json
import os
import re
import time
import tracemalloc
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from tests.fixturegen import Tree, canon, dumps, sha256
from unrm.engine import api, core, replay
from unrm.engine.bash import _fragments
from unrm.engine.records import _HINT_PATH, DUP_CONFLICT, LOSSY_EDIT, LOSSY_READ, parse_ts
from unrm.engine.replay import SKEW


def scan(t: Tree) -> api.Index:
    t.finish()
    return api.scan(t.claude)


def rec_of(idx: api.Index, path: str) -> api.FileRecord:
    return idx.files[canon(path)]


# RT-01 ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cmd", "src"),
    [
        ("cp /elsewhere/x.txt a.txt", "Bash cp"),
        ("mv /elsewhere/x.txt a.txt", "Bash mv"),
        ("echo x > a.txt.tmp && mv -f a.txt.tmp a.txt", "Bash mv"),
        ("cp /elsewhere/a.txt .", "Bash cp"),  # into the cwd: target is ./a.txt
    ],
)
def test_mv_cp_untracked_source_over_tracked_marks_unknown(
    tmp_path: Path, cmd: str, src: str
) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "v1\n")
    s.bash(cmd)
    rec = rec_of(scan(t), s.abs("a.txt"))
    assert rec.versions[-1].quality is api.Quality.UNKNOWN
    assert rec.versions[-1].source.value == src
    assert rec.stale_by is not None


def test_mv_tracked_source_still_carries_state(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt.tmp", "new\n")
    s.write("a.txt", "old\n")
    s.bash("mv -f a.txt.tmp a.txt")
    rec = rec_of(scan(t), s.abs("a.txt"))
    assert rec.best is not None and rec.best.quality is api.Quality.EXACT
    assert api.content(rec, rec.best) == b"new\n" and rec.stale_by is None


# RT-02 ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "cmd",
    [
        "git reset --hard",
        "git reset --hard HEAD~1",
        "git stash",
        "git stash -u",
        "git stash push -m wip",
        "git stash pop",
        "git checkout other-branch",
        "git switch dev",
        "git pull",
        "git clean -fd",
        "git clean -fdx",
        "git clean -ffdx",
        "git clean -xdf",
        "git -C sub clean -fd",
        "git clean -fd sub",
        "git clean --no-dry -fd",
        "git clean -fd --excl build",
        "git clean -n -fd --no-dry-run",
        "git clean -fd --pathspec-from list.txt",
        "git clean -fd --pathspec list.txt",
        "git clean -fd --bogus x sub",
    ],
)
def test_git_worktree_rewrites_untrack_repo_files(tmp_path: Path, cmd: str) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("sub/d.txt", "d\n")
    s.bash(cmd)
    rec = rec_of(scan(t), s.abs("sub/d.txt"))
    assert rec.versions[-1].quality is api.Quality.UNKNOWN
    assert rec.stale_by is not None and rec.stale_by.command == cmd


# RT-03 ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "cmd", ["ruff format src/", "black .", "prettier -w .", "rsync -a ../backup/ .", "black src"]
)
def test_dir_operand_taints_children(tmp_path: Path, cmd: str) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("src/e.py", "x = 1\n")
    s.bash(cmd)
    assert rec_of(scan(t), s.abs("src/e.py")).versions[-1].quality is api.Quality.UNKNOWN


@pytest.mark.parametrize(
    "cmd",
    [
        "cd src",
        "cd src && ls",
        "ls src/",
        "git add .",
        "git clean -n src",
        "git clean --dry-run -fdx",
        "git clean -i",
        "git clean --dry -fdx",
        "git clean --inter -fd",
    ],
)
def test_cd_and_read_only_dir_operands_do_not_taint(tmp_path: Path, cmd: str) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("src/e.py", "x = 1\n")
    s.bash(cmd)
    assert rec_of(scan(t), s.abs("src/e.py")).versions[-1].quality is api.Quality.EXACT


# RT-04 ---------------------------------------------------------------------------------


def test_mv_ambiguous_dest_is_unknown(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("o19.txt", "o\n")
    s.bash("mv o19.txt dir")
    idx = scan(t)
    src = rec_of(idx, s.abs("o19.txt"))
    assert src.removed_by is not None and src.removed_by.source is api.Source.BASH_MV
    assert src.versions[-1].quality is api.Quality.ABSENT
    dst = idx.files.get(canon(s.abs("dir")))
    assert dst is None or dst.best is None


def test_mv_dotted_rename_still_exact(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.py", "a\n")
    s.bash("mv a.py b.py")
    rec = rec_of(scan(t), s.abs("b.py"))
    assert rec.best is not None and api.content(rec, rec.best) == b"a\n"


# RT-05 / RT-06 -------------------------------------------------------------------------


def test_text_block_non_string_does_not_crash(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.raw(
        {
            "type": "assistant",
            "uuid": "u1",
            "message": {
                "content": [
                    {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "/x"}}
                ]
            },
        }
    )
    s.raw(
        {
            "type": "user",
            "uuid": "u2",
            "message": {
                "content": [
                    {"type": "tool_result", "tool_use_id": "t1", "content": [{"text": 5}]},
                ]
            },
        }
    )
    idx = scan(t)
    assert idx.stats.skipped["read_unparsed"] == 1


@pytest.mark.parametrize("ts", ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00"])
def test_parse_ts_out_of_range_returns_none(tmp_path: Path, ts: str) -> None:
    assert parse_ts(ts) is None
    t = Tree(tmp_path)
    s = t.session()
    rec = {"type": "user", "timestamp": ts, "message": {"content": [{"type": "tool_result"}]}}
    s.raw(rec)
    assert scan(t).stats.skipped["bad_timestamp"] == 1


def _base_lines(root: Path) -> list[dict[str, Any]]:
    t = Tree(root)
    s = t.session()
    s.write("a.py", "a\nb\n")
    s.edit("a.py", "b", "c")
    s.read("a.py")
    s.bash("rm -r sub && mv a.py b.py", edit_diff={"a.py": ("a\nc\n", "a\nd\n")})
    s.snapshot({"a.py": "a\nd\n", "n.py": None})
    sub = s.subagent(version="2.1.326")
    t.files[canon(sub.abs("z.py"))] = "z\n"
    sub.read("z.py")
    return [json.loads(x) for x in s.lines + sub.lines]


_ODD: list[Any] = [
    None,
    5,
    -1,
    10**30,
    1.5e308,
    True,
    "",
    "x",
    "0001-01-01T00:00:00+14:00",
    "9999-12-31T23:59:59-14:00",
    "2026-13-45T99:99:99Z",
    [],
    ["a", 1],
    {},
    {"text": 5},
    {"type": "text", "text": ["x"]},
]


def _mutate(obj: Any, data: st.DataObject) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            choice = data.draw(st.integers(0, 12))
            if choice == 0:
                continue  # missing key
            out[k] = data.draw(st.sampled_from(_ODD)) if choice == 1 else _mutate(v, data)
        return out
    if isinstance(obj, list):
        return [_mutate(x, data) for x in obj]
    return data.draw(st.sampled_from(_ODD)) if data.draw(st.integers(0, 8)) == 0 else obj


@settings(
    max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(st.data())
def test_mutated_records_never_crash(tmp_path_factory: pytest.TempPathFactory, data: Any) -> None:
    root = tmp_path_factory.mktemp("fuzz")
    lines = [_mutate(r, data) for r in _base_lines(root)]
    proj = root / ".claude" / "projects" / "p"
    proj.mkdir(parents=True, exist_ok=True)
    (proj / "s.jsonl").write_text("".join(dumps(x) + "\n" for x in lines))
    idx = api.scan(root / ".claude")
    for rec in idx.files.values():
        for v in rec.versions:
            api.content(rec, v)
    api.verify(idx)


# RT-08 ---------------------------------------------------------------------------------


def test_many_multi_path_ops_scale(tmp_path: Path) -> None:
    proj = tmp_path / ".claude" / "projects" / "p"
    proj.mkdir(parents=True)
    out = []
    for i in range(100_000):
        p = f"/w/d{i % 50}/f{i}.txt"
        out.append(
            {
                "type": "assistant",
                "uuid": f"a{i}",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": f"w{i}",
                            "name": "Write",
                            "input": {"file_path": p, "content": "x\n"},
                        }
                    ]
                },
            }
        )
        out.append(
            {
                "type": "user",
                "uuid": f"r{i}",
                "message": {"content": [{"type": "tool_result", "tool_use_id": f"w{i}"}]},
            }
        )
    s_jsonl = proj / "s.jsonl"
    s_jsonl.write_text("".join(dumps(x) + "\n" for x in out))
    t0 = time.perf_counter()
    api.scan(tmp_path / ".claude")  # baseline: the same tree before any Bash ops
    base = time.perf_counter() - t0
    n_writes = len(out)
    for i in range(2_000):
        d = f"/w/d{i % 50}"
        cmd = f"rm -rf /q{i} && mv {d}/none{i} /w/r{i}/ && rm {d}/*.x && sed -i s/a/b/ /w/*/f{i}.md"
        out.append(
            {
                "type": "assistant",
                "uuid": f"b{i}",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": f"c{i}",
                            "name": "Bash",
                            "input": {"command": cmd},
                        }
                    ]
                },
            }
        )
        out.append(
            {
                "type": "user",
                "uuid": f"s{i}",
                "message": {"content": [{"type": "tool_result", "tool_use_id": f"c{i}"}]},
                "toolUseResult": {"stdout": "", "stderr": "", "interrupted": False},
            }
        )
    with s_jsonl.open("a") as f:
        f.write("".join(dumps(x) + "\n" for x in out[n_writes:]))
    t0 = time.perf_counter()
    idx = api.scan(tmp_path / ".claude")
    # A ratio, not a wall-clock limit: slow runners and old Pythons scale both scans alike.
    # Linear replay costs ~1.5x the baseline; the quadratic bug (RT-08) cost ~20x.
    assert time.perf_counter() - t0 < 6 * base
    assert len(idx.files) == 100_000


# RT-09 ---------------------------------------------------------------------------------


def test_cross_session_skew_detected_by_original_file(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    a, b = t.session(), t.session()
    a.write("f.txt", "A-old\n")
    t.clock -= timedelta(hours=1)  # B's clock is behind, so B sorts before A
    b.write("f.txt", "B-new\n")  # originalFile = A-old proves A came first
    rec = rec_of(scan(t), a.abs("f.txt"))
    assert rec.best is not None
    assert api.content(rec, rec.best) == b"B-new\n" or rec.best.warnings
    assert rec.versions[-1].quality is not api.Quality.EXACT


@pytest.mark.parametrize("writer", ["session", "subagent"])
def test_same_session_revert_is_not_skew(tmp_path: Path, writer: str) -> None:
    t = Tree(tmp_path)
    a = t.session()
    b = a.subagent() if writer == "subagent" else t.session()
    a.write("f.txt", "v1\n")
    b.write("f.txt", "v2\n")
    a.write("f.txt", "v1\n")  # base v2 == current state: a real revert
    rec = rec_of(scan(t), a.abs("f.txt"))
    assert rec.versions[-1].quality is api.Quality.EXACT


# RT-11 ---------------------------------------------------------------------------------


def test_conflicting_duplicate_uuid_warns(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    c = t.session()
    c.write("g.txt", "first\n")
    t.finish()
    d = t.projects / "other" / "d.jsonl"
    d.parent.mkdir(parents=True)
    d.write_text("\n".join(x.replace("first", "second") for x in c.lines) + "\n")
    os.utime(d, (c.path.stat().st_mtime + 10,) * 2)
    idx = api.scan(t.claude)
    assert idx.stats.skipped["dup_conflict"] >= 1
    rec = rec_of(idx, c.abs("g.txt"))
    assert rec.best is not None and api.content(rec, rec.best) == b"first\n"
    assert DUP_CONFLICT in rec.best.warnings


def test_identical_duplicates_do_not_warn(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    c = t.session()
    c.write("g.txt", "first\n")
    t.session(resume_from=c)
    idx = scan(t)
    assert idx.stats.skipped["dup_conflict"] == 0
    assert idx.stats.duplicates > 0


# RT-12 ---------------------------------------------------------------------------------


def test_symlinked_blob_ignored(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.snapshot({"linked.txt": "inside\n"})
    t.finish()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n")
    (blob,) = (t.file_history / s.session_id).iterdir()
    blob.unlink()
    blob.symlink_to(outside)
    idx = api.scan(t.claude)
    assert idx.stats.skipped["unsafe_blob"] == 1
    rec = idx.files.get(canon(s.abs("linked.txt")))
    assert rec is None or all(v.source is not api.Source.FILE_HISTORY for v in rec.versions)


# RT-16 ---------------------------------------------------------------------------------


def test_read_fallback_long_line_not_full(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    sub = s.subagent(version="2.1.326")  # old subagent: Read results without toolUseResult
    t.files[canon(sub.abs("long.txt"))] = "short\n" + "y" * 2000 + "\n"
    sub.read("long.txt")
    idx = scan(t)
    assert canon(sub.abs("long.txt")) not in idx.files
    assert idx.stats.skipped["read_truncated"] == 1


# RT-17 ---------------------------------------------------------------------------------


def _respace(line: str) -> str:
    """Default json.dumps separators and reversed key order (type no longer first)."""

    def rev(o: Any) -> Any:
        if isinstance(o, dict):
            return {k: rev(v) for k, v in reversed(list(o.items()))}
        return [rev(x) for x in o] if isinstance(o, list) else o

    return json.dumps(rev(json.loads(line)), ensure_ascii=False)


def test_noncompact_records_parsed(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.py", "a\n")
    s.snapshot({"b.py": "b\n"})
    s.raw({"type": "mystery-record", "filePath": "/w/m.py"})
    compact = {p: r.best.sha256 for p, r in scan(t).files.items() if r.best}
    s.lines = [_respace(x) for x in s.lines]
    idx = scan(t)
    assert {p: r.best.sha256 for p, r in idx.files.items() if r.best} == compact
    assert len(compact) == 2
    assert idx.stats.unknown_shapes["mystery-record"] == 1


# fix round 3 ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "cmd",
    [
        'T=$(mktemp); jq . a.json > "$T" && mv "$T" a.json',
        'cp "$SRC" a.json',
        "for x in a b; do cp /tmp/$x a.json; done",
    ],
)
def test_mv_from_variable_source_marks_dest_unknown(tmp_path: Path, cmd: str) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.json", "{}\n")
    s.bash(cmd)
    s.bash("cp a.json a.bak")
    idx = scan(t)
    assert rec_of(idx, s.abs("a.json")).versions[-1].quality is api.Quality.UNKNOWN
    bak = idx.files.get(canon(s.abs("a.bak")))
    assert bak is None or bak.versions[-1].quality is api.Quality.UNKNOWN


def test_sed_inplace_glob_taints_matches(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("n22.txt", "a\n")
    s.write("keep.md", "a\n")
    s.write("sub/deep.txt", "a\n")
    s.bash("sed -i 's/a/b/' *.txt")
    idx = scan(t)
    assert rec_of(idx, s.abs("n22.txt")).versions[-1].quality is api.Quality.UNKNOWN
    assert rec_of(idx, s.abs("keep.md")).versions[-1].quality is api.Quality.EXACT
    assert rec_of(idx, s.abs("sub/deep.txt")).versions[-1].quality is api.Quality.EXACT


@pytest.mark.parametrize(
    ("cmd", "stdout", "tainted"),
    [
        ("git pull", "Already up to date.\n", False),
        ("git pull", "Already up-to-date.\n", False),
        ("git pull", "Updating 1..2\nFast-forward\n", True),
        ("git stash", "No local changes to save\n", False),
        ("git stash pop", "", True),
        ("git pull && git -C other pull", "Already up to date.\n", True),
    ],
)
def test_noop_pull_and_stash_skip_repo_taint(
    tmp_path: Path, cmd: str, stdout: str, tainted: bool
) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("f.txt", "a\n")
    s.write("other/g.txt", "a\n")
    s.bash(cmd, stdout=stdout)
    q = rec_of(scan(t), s.abs("f.txt")).versions[-1].quality
    assert (q is api.Quality.UNKNOWN) is tainted


# RT-29 ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "pair",
    [("sub", "sub"), ("main", "sub"), ("sub", "main"), ("session", "session")],
    ids=["sub-sub", "main-sub", "sub-main", "session-session"],
)
def test_skew_between_subagents_detected(tmp_path: Path, pair: tuple[str, str]) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("f.txt", "old\n")

    def writer(kind: str) -> Any:
        return {"sub": s.subagent, "main": lambda: s, "session": t.session}[kind]()

    a, b = writer(pair[0]), writer(pair[1])
    t.clock += timedelta(seconds=30)
    a.write("f.txt", "from-A\n")
    t.clock -= timedelta(seconds=15)
    b.write("f.txt", "from-B\n")  # originalFile = from-A proves A came first
    rec = rec_of(scan(t), s.abs("f.txt"))
    assert rec.versions[-1].quality is api.Quality.UNKNOWN
    assert rec.versions[-1].note == SKEW
    assert rec.best is not None
    assert api.content(rec, rec.best) != b"from-A\n"
    assert rec.stale_by is not None


def test_subagents_in_order_stay_exact(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("f.txt", "old\n")
    a, b = s.subagent(), s.subagent()
    a.write("f.txt", "from-A\n")
    b.write("f.txt", "from-B\n")
    rec = rec_of(scan(t), s.abs("f.txt"))
    assert rec.versions[-1].quality is api.Quality.EXACT
    assert rec.best is not None
    assert api.content(rec, rec.best) == b"from-B\n"
    assert rec.stale_by is None


# RT-30 / fix-plan 10 -------------------------------------------------------------------


def _reader(t: Tree, old: bool) -> Any:
    """The main session reads with toolUseResult; an old subagent's Reads carry only text."""
    s = t.session()
    return s.subagent(version="2.1.326") if old else s


@pytest.mark.parametrize("old", [False, True], ids=["toolUseResult", "tool_result"])
@pytest.mark.parametrize("ranged", [False, True], ids=["full", "range"])
def test_lossy_read_unknown(tmp_path: Path, ranged: bool, old: bool) -> None:
    t = Tree(tmp_path)
    r = _reader(t, old)
    t.files[canon(r.abs("data.csv"))] = "caf\ufffd,1\n"
    if ranged:
        r.read("data.csv", offset=1, limit=1)
    else:
        r.read("data.csv")
    rec = rec_of(scan(t), r.abs("data.csv"))
    assert rec.versions[-1].quality is api.Quality.UNKNOWN
    assert rec.versions[-1].note == LOSSY_READ
    assert rec.versions[-1].source is api.Source.READ
    assert rec.best is None


@pytest.mark.parametrize("old", [False, True], ids=["toolUseResult", "tool_result"])
def test_normal_read_stays_exact(tmp_path: Path, old: bool) -> None:
    t = Tree(tmp_path)
    r = _reader(t, old)
    t.files[canon(r.abs("data.csv"))] = "cafe,1\n"
    r.read("data.csv")
    rec = rec_of(scan(t), r.abs("data.csv"))
    assert rec.best is not None
    assert rec.best.quality is api.Quality.EXACT
    assert rec.versions[-1].note is None


@pytest.mark.parametrize("original", [True, False])
@pytest.mark.parametrize("multi", [False, True])
def test_lossy_edit_is_unknown(tmp_path: Path, multi: bool, original: bool) -> None:
    # bug 5: Claude Code showed a non-UTF-8 file with U+FFFD; editing that text can't give the
    # real bytes back, so the result is unknown, not exact
    t = Tree(tmp_path)
    s = t.session()
    t.files[canon(s.abs("data.csv"))] = "caf\ufffd,1\nend\n"  # a latin-1 file as Claude saw it
    if multi:
        s.multi_edit("data.csv", [("end", "END")], original=original)
    else:
        s.edit("data.csv", "caf\ufffd,1", "cafe,1", original=original)
    rec = rec_of(scan(t), s.abs("data.csv"))
    last = rec.versions[-1]
    assert last.quality is api.Quality.UNKNOWN
    if original or not multi:  # with neither a logged original nor U+FFFD in old_string, the
        assert last.note == LOSSY_EDIT  # file was never seen whole: unknown for that reason
    assert rec.best is None


@pytest.mark.parametrize("multi", [False, True])
def test_edit_of_bom_file_is_unknown(tmp_path: Path, multi: bool) -> None:
    # bug 6: Claude Code logs a UTF-16 file as decoded text with a leading U+FEFF; unrm would
    # write it back as UTF-8, so the version can't be exact
    t = Tree(tmp_path)
    s = t.session()
    t.files[canon(s.abs("u16.txt"))] = "\ufeffone\ntwo\n"
    if multi:
        s.multi_edit("u16.txt", [("two", "TWO")], original=True)
    else:
        s.edit("u16.txt", "two", "TWO", original=True)
    rec = rec_of(scan(t), s.abs("u16.txt"))
    assert rec.versions[-1].quality is api.Quality.UNKNOWN
    assert rec.versions[-1].note == LOSSY_EDIT and rec.best is None


def test_read_before_a_bom_edit_is_not_exact(tmp_path: Path) -> None:
    # bug 6, seen in a real Claude Code run: Read shows a UTF-16 file without its BOM, so only
    # the later edit's originalFile reveals the encoding; the earlier read can't be exact either
    t = Tree(tmp_path)
    s = t.session()
    key = canon(s.abs("u16.txt"))
    t.files[key] = "one\ntwo\n"
    s.read("u16.txt")
    t.files[key] = "\ufeffone\ntwo\n"
    s.edit("u16.txt", "two", "TWO", original=True)
    rec = rec_of(scan(t), s.abs("u16.txt"))
    assert rec.best is None
    assert all(v.quality is not api.Quality.EXACT for v in rec.versions)


def test_normal_edit_after_lossy_check_stays_exact(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "one\ntwo\n")
    s.edit("a.txt", "two", "2")
    rec = rec_of(scan(t), s.abs("a.txt"))
    assert rec.best is not None and rec.best.quality is api.Quality.EXACT


def test_lossy_read_after_write_keeps_best(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("data.csv", "caf\u00e9,1\n")
    t.files[canon(s.abs("data.csv"))] = "caf\ufffd,1\n"  # re-encoded outside Claude
    s.read("data.csv")
    rec = rec_of(scan(t), s.abs("data.csv"))
    assert rec.best is not None
    assert rec.best.source is api.Source.WRITE
    assert rec.best.quality is api.Quality.EXACT
    assert rec.stale_by is rec.versions[-1]
    assert rec.versions[-1].quality is api.Quality.UNKNOWN
    assert rec.versions[-1].note == LOSSY_READ


@pytest.mark.parametrize("prior", ["new", "own", "lossy"])
def test_write_with_fffd_stays_exact(tmp_path: Path, prior: str) -> None:
    # item 18: a Write's text is what Claude Code wrote, so a U+FFFD in it is real (UTF-8
    # EF BF BD); a logged original that shows U+FFFD is a lossy view, not an exact version
    t = Tree(tmp_path)
    s = t.session()
    if prior == "own":
        s.write("data.csv", "caf�,1\n")
    elif prior == "lossy":
        t.files[canon(s.abs("data.csv"))] = "caf�,1\n"  # a latin-1 file as Claude saw it
    s.write("data.csv", "caf�,2\n")
    rec = rec_of(scan(t), s.abs("data.csv"))
    assert [v.source for v in rec.versions] == [api.Source.WRITE] * (2 if prior == "own" else 1)
    assert all(v.quality is api.Quality.EXACT for v in rec.versions)
    assert rec.best is not None and rec.best.source is api.Source.WRITE
    assert api.content(rec, rec.best) == b"caf\xef\xbf\xbd,2\n"


@pytest.mark.parametrize("multi", [False, True])
def test_edit_adding_fffd_stays_exact(tmp_path: Path, multi: bool) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "one\ntwo\n")
    if multi:
        s.multi_edit("a.txt", [("two", "t�o")])
    else:
        s.edit("a.txt", "two", "t�o")
    rec = rec_of(scan(t), s.abs("a.txt"))
    assert rec.best is not None
    assert rec.best.source is (api.Source.MULTI_EDIT if multi else api.Source.EDIT)
    assert rec.best.quality is api.Quality.EXACT
    assert api.content(rec, rec.best) == "one\nt�o\n".encode()


# RT-31 ---------------------------------------------------------------------------------


@pytest.mark.parametrize("where", ["cmd", "heredoc", "hint"])
def test_long_token_scan_is_linear(tmp_path: Path, where: str) -> None:
    tok = "0123456789abcdef" * 62_500  # 1 MB, no '.' or '/'
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "v1\n")
    if where == "cmd":
        s.bash("foo " + tok)
    elif where == "heredoc":
        s.bash("python3 gen.py <<'EOF'\n" + tok + "\nEOF")
    else:
        s.bash("make build", extra_tur={"staleReadFileStateHint": tok})
    t.finish()
    t0 = time.perf_counter()
    idx = api.scan(t.claude)
    assert time.perf_counter() - t0 < 5.0
    rec_of(idx, s.abs("a.txt"))


# the HEAD (quadratic) patterns, verbatim: the oracles the linear rewrites must match
OLD_FRAGMENT = re.compile(r"[\w.~+@%-]*[./][\w./~+@%-]*")
OLD_HINT_PATH = re.compile(r"(?:[A-Za-z]:)?[\w.~+@%-]*/[\w./~+@%-]+")
ALPHABET = ["a", "C", "Z", "9", "_", "é", ".", "/", "~", "+", "@", "%", "-"] + [
    ":", " ", "\\", '"', "'", "\n", "$", "*",
]  # fmt: skip
_REGEX_TEXT = st.one_of(
    st.text(alphabet=st.sampled_from(ALPHABET), max_size=40), st.text(max_size=30)
)


@settings(max_examples=1000, deadline=None)
@given(_REGEX_TEXT)
@example("x.y z/ .. -a")
@example("ab")
@example("a" * 50)
@example("...//")
def test_fragments_match_old_regex(s: str) -> None:
    assert _fragments(s) == OLD_FRAGMENT.findall(s)


@settings(max_examples=1000, deadline=None)
@given(_REGEX_TEXT)
@example("aC:/b")
@example(" C:aD:/x")
@example("C:/x")
@example("C:/")
@example("x:/")
@example("ab/")
@example("a/bC:/d")
@example("a" * 50)
def test_hint_paths_match_old_regex(s: str) -> None:
    assert _HINT_PATH.findall(s) == OLD_HINT_PATH.findall(s)


# RT-32 / fix-plan 12 -------------------------------------------------------------------


def test_big_file_many_edits_memory_is_bounded(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    path = canon(s.abs("big.txt"))
    s.write("big.txt", "".join(f"line {i:06d} {'x' * 67}\n" for i in range(26_000)))
    shas = [sha256(t.files[path])]
    sizes = [len(t.files[path].encode())]
    keep = {0: t.files[path]}
    for k in range(300):
        s.edit("big.txt", f"line {k * 86:06d} ", f"LINE {k * 86:06d} ", original=False)
        shas.append(sha256(t.files[path]))
        sizes.append(len(t.files[path].encode()))
        if k + 1 in (150, 300):
            keep[k + 1] = t.files[path]
    t.finish()
    tracemalloc.start()
    try:
        idx = api.scan(t.claude)
        scan_peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.reset_peak()
        rec = rec_of(idx, s.abs("big.txt"))
        got = {i: api.content(rec, rec.versions[i]) for i in (150, 0, 300)}
        content_peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert len(rec.versions) == 301
    assert [v.sha256 for v in rec.versions] == shas
    assert [v.size for v in rec.versions] == sizes
    assert rec.best is rec.versions[300]
    assert got == {i: keep[i].encode() for i in (150, 0, 300)}
    assert scan_peak < 100_000_000
    assert content_peak < 100_000_000


def test_content_lines_up_after_skew(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    a, b = t.session(), t.session()
    a.write("f.txt", "A-old\n")
    t.clock -= timedelta(hours=1)
    b.write("f.txt", "B-new\n")
    t.clock += timedelta(hours=2)
    a.edit("f.txt", "A-old", "D", before="A-old\n")
    a.write("f.txt", "E-last\n")
    rec = rec_of(scan(t), a.abs("f.txt"))
    got = [api.content(rec, v) for v in rec.versions]
    assert got == [b"A-old\n", b"B-new\n", None, b"A-old\n", b"D\n", b"E-last\n"]
    for v, data in zip(rec.versions, got, strict=True):
        assert data is None or sha256(data) == v.sha256


def test_timeline_diffs_replay_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("f.txt", "".join(f"l{i}\n" for i in range(40)))
    for i in range(30):
        s.edit("f.txt", f"l{i}\n", f"L{i}\n", original=False)
    rec = rec_of(scan(t), s.abs("f.txt"))
    calls = 0
    real = replay.step

    def counting(state: Any, ev: Any) -> Any:
        nonlocal calls
        calls += 1
        return real(state, ev)

    monkeypatch.setattr(replay, "step", counting)
    for a, b in zip(rec.versions, rec.versions[1:], strict=False):
        api.unified_diff(a, b)
    assert calls <= len(rec.versions)


def test_going_back_replays_from_a_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(core, "_EVERY", 8, raising=False)  # raising=False: red on the bound at HEAD
    t = Tree(tmp_path)
    s = t.session()
    s.write("f.txt", "".join(f"l{i}\n" for i in range(120)))
    for i in range(120):
        s.edit("f.txt", f"l{i}\n", f"L{i}\n", original=False)
    vs = rec_of(scan(t), s.abs("f.txt")).versions
    assert len(vs) == 121
    calls = 0
    real = replay.step

    def counting(state: Any, ev: Any) -> Any:
        nonlocal calls
        calls += 1
        return real(state, ev)

    monkeypatch.setattr(replay, "step", counting)
    api.unified_diff(vs[-2], vs[-1])
    api.unified_diff(vs[-3], vs[-2])  # may replay once from the start and saves the checkpoints
    for i in range(len(vs) - 3, 0, -1):
        calls = 0
        diff = api.unified_diff(vs[i - 1], vs[i])
        assert (
            "(content not available)" not in diff
        )  # content() sha256-checks every rebuilt version
        assert calls <= 8 + 1  # bounded by replay steps, not time


def test_content_refuses_changed_backup(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.snapshot({"f.txt": "from backup\n"})
    s.write("f.txt", "later\n")
    rec = rec_of(scan(t), s.abs("f.txt"))
    v = rec.versions[0]
    assert v.source is api.Source.FILE_HISTORY
    assert v is not rec.best
    next(t.file_history.rglob("*@v1")).write_bytes(b"tampered\n")
    assert api.content(rec, v) is None
    assert api.content(rec, rec.best) == b"later\n"


# fix-plan #6 (SE#1) --------------------------------------------------------------------


def exacts(rec: api.FileRecord) -> list[bytes]:
    return [api.content(rec, v) for v in rec.versions if v.quality is api.Quality.EXACT]


@pytest.mark.parametrize(
    ("flags", "kept"),
    [
        ("cp -n", True),
        ("cp --no-clobber", True),
        ("cp -i", True),
        ("cp --interactive", True),
        ("cp -u", True),
        ("cp --update", True),
        ("cp --update=older", True),
        ("cp -l", True),
        ("cp --link", True),
        ("cp -rn", True),
        ("cp -an", True),
        ("mv -n", True),
        ("mv --no-clobber", True),
        ("mv -i", True),
        ("cp", False),
        ("mv", False),
        ("cp -rf", False),
        ("mv -fv", False),
    ],
)
def test_no_clobber_flags_never_copy_onto_existing_target(
    tmp_path: Path, flags: str, kept: bool
) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "alpha\n")
    s.write("b.txt", "beta\n")
    s.bash(f"{flags} b.txt a.txt")
    rec = rec_of(scan(t), s.abs("a.txt"))
    assert rec.best is not None and rec.best.quality is api.Quality.EXACT
    if kept:
        assert rec.versions[-1].quality is api.Quality.UNKNOWN
        assert b"beta\n" not in exacts(rec)
        assert api.content(rec, rec.best) == b"alpha\n"
    else:
        assert api.content(rec, rec.best) == b"beta\n"


def test_no_clobber_onto_known_absent_target_copies(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "alpha\n")
    s.write("b.txt", "beta\n")
    s.bash("rm a.txt && cp -n b.txt a.txt")
    rec = rec_of(scan(t), s.abs("a.txt"))
    assert rec.best is not None and rec.best.quality is api.Quality.EXACT
    assert api.content(rec, rec.best) == b"beta\n"


def test_no_clobber_onto_unseen_target_is_unknown(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("b.txt", "beta\n")
    s.bash("cp -n b.txt c.txt")
    rec = rec_of(scan(t), s.abs("c.txt"))
    assert rec.versions[-1].quality is api.Quality.UNKNOWN
    assert exacts(rec) == [] and rec.best is None


def test_mv_no_clobber_into_dir_keeps_target_and_source(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("b.txt", "beta\n")
    s.write("sub/b.txt", "old\n")
    s.bash("mv -n b.txt sub/")
    dst = rec_of(scan(t), s.abs("sub/b.txt"))
    assert dst.versions[-1].quality is api.Quality.UNKNOWN and exacts(dst) == [b"old\n"]
    src = rec_of(scan(t), s.abs("b.txt"))
    assert src.versions[-1].quality is api.Quality.EXACT and src.removed_by is None


# RT-28 ---------------------------------------------------------------------------------


def test_rt28_subshell_and_pushd_heredocs_land_in_subfolder(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    for name, top, sub in (("a", "keep", "orig"), ("b", "keep-b", "orig-b")):
        s.write(f"{name}.txt", top + "\n")
        s.write(f"sub/{name}.txt", sub + "\n")
    s.bash("pushd sub && cat > a.txt <<'EOF'\nnew\nEOF")
    s.bash("(cd sub; cat > b.txt <<'EOF'\nnew-b\nEOF\n)")
    idx = scan(t)
    for rel, want, source in (
        ("a.txt", b"keep\n", "Write"),
        ("b.txt", b"keep-b\n", "Write"),
        ("sub/a.txt", b"new\n", "Bash heredoc"),
        ("sub/b.txt", b"new-b\n", "Bash heredoc"),
    ):
        rec = rec_of(idx, s.abs(rel))
        assert rec.best is not None and rec.best.quality is api.Quality.EXACT, rel
        assert api.content(rec, rec.best) == want, rel
        assert rec.best.source.value == source, rel
        assert rec.stale_by is None, rel


@pytest.mark.parametrize(
    "cmd",
    [
        "cd $D && cat > a.txt <<'EOF'\nnew\nEOF",
        "cd $(git rev-parse --show-toplevel) && cat > a.txt <<'EOF'\nnew\nEOF",
        "popd && cat > a.txt <<'EOF'\nnew\nEOF",
        "(cd sub; case $x in y) cat > a.txt <<'EOF'\nnew\nEOF\n;; esac)",
    ],
)
def test_rt28_unfollowable_cd_never_fabricates(tmp_path: Path, cmd: str) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "keep\n")
    s.write("sub/a.txt", "orig\n")
    s.bash(cmd)
    idx = scan(t)
    for rel in ("a.txt", "sub/a.txt"):
        assert all(v.source.value != "Bash heredoc" for v in rec_of(idx, s.abs(rel)).versions), rel


@pytest.mark.parametrize(
    "cmd",
    [
        "cd $D && echo x > a.txt",
        "cd - && cat > a.txt <<'EOF'\nnew\nEOF",
        "cd $D; rm a.txt",
        "cd $D && sed -i s/a/b/ a.txt",
        "cd $D && mv b.txt a.txt",
        "cd $(git rev-parse --show-toplevel) && echo x >> sub/a.txt",
    ],
)
def test_unfollowable_cd_then_relative_write_is_never_exact(tmp_path: Path, cmd: str) -> None:
    # bug 3 (T-261215-d9y-05): after a cd we can't follow, a relative target could be any file
    # with that name; every tracked file it may name is stale, none keeps an exact label
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "keep\n")
    s.write("sub/a.txt", "orig\n")
    s.write("other/z.txt", "z\n")
    s.bash(cmd)
    idx = scan(t)
    hit = "sub/a.txt" if "sub/a.txt" in cmd else "a.txt"
    for rel in {"a.txt", "sub/a.txt"} if hit == "a.txt" else {"sub/a.txt"}:
        rec = rec_of(idx, s.abs(rel))
        assert rec.stale_by is not None or (rec.best and rec.best.quality is not api.Quality.EXACT)
        assert rec.best is not None and api.content(rec, rec.best) in (b"keep\n", b"orig\n")
    assert rec_of(idx, s.abs("other/z.txt")).stale_by is None


@pytest.mark.parametrize(
    "rel", [".claude/settings.local.json", ".claude/settings.json", ".claude/plugins.json"]
)
def test_files_claude_code_rewrites_are_never_plain_exact(tmp_path: Path, rel: str) -> None:
    # bug 7 (field test cp mismatch): Claude Code itself rewrites its settings files (e.g. an
    # "always allow" click), outside any tool call; a copy of one must not inherit an exact label
    t = Tree(tmp_path)
    s = t.session()
    s.write(rel, '{"a": 1}\n')
    s.write("notes.json", '{"n": 1}\n')
    s.bash(f"cp {rel} backup.json")
    idx = scan(t)
    rec = rec_of(idx, s.abs(rel))
    assert rec.best is not None and rec.best.quality is api.Quality.EXACT
    assert rec.stale_by is not None and "Claude Code" in (rec.stale_by.note or "")
    copy = rec_of(idx, s.abs("backup.json"))
    assert copy.best is None or copy.best.quality is not api.Quality.EXACT
    assert rec_of(idx, s.abs("notes.json")).stale_by is None


# fix-plan #9 (SE#2): scripts run by file name ------------------------------------------


@pytest.mark.parametrize(
    ("cmd", "stale"),
    [
        ("python fix.py", True),
        ("python3 -m tool", True),
        ("node gen.js", True),
        ("ruby x.rb", True),
        ("bash fmt.sh", True),
        ("sh x.sh", True),
        ("./script.sh", True),
        ("./bin/tool", True),
        ("uv run python fix.py", True),
        ("pytest -q", False),
        ("python -m pytest -q", False),
        ('python -c "print(1)"', False),
        ("node --check gen.js", False),
        ("python3 --version", False),
        ("(python fix.py)", True),  # a subshell edge cuts the segment; the script still runs
        ("x=$(./gen.sh)", True),
        ("(pytest -q)", False),
    ],
)
def test_script_runs_soft_taint_cwd_tree(tmp_path: Path, cmd: str, stale: bool) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "v1\n")
    s.write("sub/b.txt", "v1\n")
    s.bash(cmd)
    idx = scan(t)
    for rel in ("a.txt", "sub/b.txt"):
        rec = rec_of(idx, s.abs(rel))
        assert (rec.stale_by is not None) is stale, (cmd, rel)
        assert rec.best is not None and api.content(rec, rec.best) == b"v1\n", (cmd, rel)


def test_script_taint_is_soft(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "v1\n")
    s.bash("python fix.py", effects={"a.txt": "v2\n"})
    s.read("a.txt")
    idx = scan(t)
    rec = rec_of(idx, s.abs("a.txt"))
    assert rec.stale_by is None
    assert rec.best is not None and rec.best.quality is api.Quality.EXACT
    assert api.content(rec, rec.best) == b"v2\n"
    assert canon(s.abs("fix.py")) not in idx.files


# fix-plan #9 follow-up: script-aware taint ------------------------------------------------
# A script whose exact text unrm knows (Claude wrote it) taints only the paths it mentions;
# an unknown or partial script, or one that names its own folder ("."), taints the cwd tree.


def _stale(idx: api.Index, s: object, rel: str) -> bool:
    return rec_of(idx, s.abs(rel)).stale_by is not None  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("run", "script", "body", "want"),
    [
        ("python fix.py", "fix.py", "open('a.txt', 'w').write('x')\n", {"a.txt"}),
        ("python3 tools/fix.py", "tools/fix.py", "p = 'out/r.txt'\n", {"out/r.txt"}),
        ("./gen.sh", "gen.sh", "#!/bin/sh\necho hi > out/\n", {"out/r.txt"}),
        ("bash gen.sh", "gen.sh", "sed -i s/a/b/ sub/b.txt\n", {"sub/b.txt"}),
        ("node gen.js", "gen.js", "require('fs').writeFileSync('a.txt', '')\n", {"a.txt"}),
        (
            "python fix.py",
            "fix.py",
            "import pathlib\nfor p in pathlib.Path('.').rglob('*'):\n    p.write_text('')\n",
            {"a.txt", "sub/b.txt", "out/r.txt"},
        ),
        ("(python fix.py)", "fix.py", "open('a.txt', 'w')\n", {"a.txt"}),
    ],
)
def test_known_script_taints_only_what_it_names(
    tmp_path: Path, run: str, script: str, body: str, want: set[str]
) -> None:
    t = Tree(tmp_path)
    s = t.session()
    for rel in ("a.txt", "sub/b.txt", "out/r.txt"):
        s.write(rel, "v1\n")
    s.write(script, body)
    s.bash(run)
    idx = scan(t)
    got = {rel for rel in ("a.txt", "sub/b.txt", "out/r.txt") if _stale(idx, s, rel)}
    assert got == want, run
    assert not _stale(idx, s, script)


@pytest.mark.parametrize(
    "body",
    [
        "import os\nopen(os.path.join('sub', 'b.txt'), 'w')\n",
        "from pathlib import Path\n(Path('sub') / 'b.txt').write_text('')\n",
        "d = 'sub'\nopen(f'{d}/b.txt', 'w')\n",
        "d = 'sub'\nopen(d + '/b.txt', 'w')\n",
        "const d = 'sub'\nrequire('fs').writeFileSync(`${d}/b.txt`, '')\n",
        "const path = require('path')\nfs.writeFileSync(path.join('sub', 'b.txt'), '')\n",
        "D=sub\necho x > $D/b.txt\n",
        "import sys\nopen(sys.argv[1], 'w')\n",
        "open('sub/%s' % name, 'w')\n",
        "open('sub/{}'.format(name), 'w')\n",
    ],
)
def test_known_script_building_paths_taints_the_tree(tmp_path: Path, body: str) -> None:
    # bug 2: a path assembled at run time names no file we can see, so the whole cwd tree is
    # unknown, not just the literal paths in the text
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "v1\n")
    s.write("sub/b.txt", "v1\n")
    s.write("gen.py", body)
    s.bash("python gen.py")
    idx = scan(t)
    assert _stale(idx, s, "sub/b.txt"), body


@pytest.mark.parametrize(
    "body",
    [
        "import pathlib\nfor p in pathlib.Path('src').rglob('*.py'):\n    p.write_text('')\n",
        "import glob\nfor p in glob.glob('**/*.py', recursive=True):\n    open(p, 'w')\n",
        "import pathlib\nfor p in pathlib.Path('.').glob('src/*.py'):\n    p.write_text('')\n",
    ],
)
def test_script_walking_one_pattern_taints_only_matches(tmp_path: Path, body: str) -> None:
    # newcomer test drive: rglob('*.py') marked notes/todo.md stale too, so its later `mv`
    # lost an exact copy; a literal glob pattern narrows the taint to matching names
    t = Tree(tmp_path)
    s = t.session()
    s.write("src/a.py", "v1\n")
    s.write("notes/todo.md", "v1\n")
    s.write("gen.py", body)
    s.bash("python gen.py")
    idx = scan(t)
    assert _stale(idx, s, "src/a.py") and not _stale(idx, s, "notes/todo.md"), body


@pytest.mark.parametrize(
    "body",
    [
        "import glob\nfor p in glob.glob('**/*', recursive=True):\n    pass\n",
        "import glob\nfor p in glob.glob('/tmp/*.txt'):\n    pass\n",
    ],
)
def test_glob_script_from_home_keeps_the_home_rule(tmp_path: Path, body: str) -> None:
    # a pattern whose fixed folder is the run folder or above can't narrow a home run
    t = Tree(tmp_path)
    s = t.session(cwd=str(tmp_path))
    s.write("top.txt", "v1\n")
    s.write("proj/a.txt", "v1\n")
    s.write("gen.py", body)
    s.bash("python gen.py")
    idx = scan(t)
    assert not _stale(idx, s, "proj/a.txt"), body


def test_unknown_or_partial_script_taints_the_tree(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "v1\n")
    s.write("sub/b.txt", "v1\n")
    s.bash("python never_seen.py")  # Claude never saw this script: anything under cwd may change
    idx = scan(t)
    assert _stale(idx, s, "a.txt") and _stale(idx, s, "sub/b.txt")


def test_script_text_at_run_time_counts(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "v1\n")
    s.write("b.txt", "v1\n")
    s.write("fix.py", "open('a.txt', 'w')\n")
    s.bash("python fix.py")
    s.write("fix.py", "open('b.txt', 'w')\n")  # rewritten after the run: must not taint b.txt
    idx = scan(t)
    assert _stale(idx, s, "a.txt") and not _stale(idx, s, "b.txt")


def test_script_run_from_home_taints_only_files_directly_in_home(tmp_path: Path) -> None:
    t = Tree(tmp_path)  # the fixture's home is tmp_path, the parent of its .claude folder
    s = t.session(cwd=str(tmp_path))
    s.write("top.txt", "v1\n")
    s.write("proj/a.txt", "v1\n")
    s.bash("python never_seen.py")
    s.bash('"$TOOLS"/gen.sh')  # a script path the parser can't expand
    s.bash("python3 -m tool")
    idx = scan(t)
    assert _stale(idx, s, "top.txt") and not _stale(idx, s, "proj/a.txt")


@pytest.mark.parametrize("run", ["python proj/tools/fix.py", "bash proj/gen.sh", "proj/run.sh"])
def test_script_run_from_home_taints_its_own_project(tmp_path: Path, run: str) -> None:
    # bug 1: a script of unknown text run from home most likely edits the project it lives in
    t = Tree(tmp_path)
    s = t.session(cwd=str(tmp_path))
    s.write("proj/a.txt", "v1\n")
    s.write("other/b.txt", "v1\n")
    s.bash(run)
    idx = scan(t)
    assert _stale(idx, s, "proj/a.txt") and not _stale(idx, s, "other/b.txt")


@pytest.mark.parametrize(
    ("cmd", "stale"),
    [
        (".venv/bin/pytest -q", False),
        ("/usr/bin/time -p ls", False),
        ("node_modules/.bin/tsc --noEmit", False),
        (".venv/bin/python fix.py", True),  # an installed interpreter still runs a script
        ("./bin/tool", True),  # the project's own bin folder holds its own scripts
    ],
)
def test_installed_tools_by_path_are_not_scripts(tmp_path: Path, cmd: str, stale: bool) -> None:
    t = Tree(tmp_path)
    s = t.session()
    s.write("a.txt", "v1\n")
    s.bash(cmd)
    assert _stale(scan(t), s, "a.txt") is stale, cmd
