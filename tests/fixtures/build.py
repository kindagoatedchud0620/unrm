"""Named fixture scenarios. Each function fills a Tree and declares what the engine must find.

Expectations follow docs/design.md, with §10 (R1-R13) taking precedence over earlier sections.
Build one by hand with:  uv run python -m tests.fixtures.build <name> <out_dir>
"""

from __future__ import annotations

import json
import sys
import unicodedata
from collections.abc import Callable
from pathlib import Path

from tests.fixturegen import Tree, canon

SCENARIOS: dict[str, Callable[[Tree], None]] = {}


def scenario(fn: Callable[[Tree], None]) -> Callable[[Tree], None]:
    SCENARIOS[fn.__name__] = fn
    return fn


def build(name: str, root: Path, seed: int = 0, default_cwd: str | None = None) -> Tree:
    t = Tree(root, seed=seed, default_cwd=default_cwd)
    SCENARIOS[name](t)
    return t.finish()


# --- Write / Edit -------------------------------------------------------------


@scenario
def write_create(t: Tree) -> None:
    s = t.session()
    s.write("a.py", "print(1)\n")
    t.expect(s.abs("a.py"), "exact", content="print(1)\n", disk="missing")


@scenario
def write_update(t: Tree) -> None:
    s = t.session()
    s.write("a.py", "v = 1\n")
    s.write("a.py", "v = 2\n")
    t.disk_file(s.abs("a.py"), "v = 2\n")
    t.expect(s.abs("a.py"), "exact", content="v = 2\n", disk="match")


@scenario
def edit_with_original(t: Tree) -> None:
    s = t.session()
    # the file existed before the session; only originalFile tells us its text
    s.edit("cfg.toml", "debug = false", "debug = true", before="name = 'x'\ndebug = false\n")
    t.disk_file(s.abs("cfg.toml"), "name = 'y'\ndebug = true\n", world=False)
    t.expect(s.abs("cfg.toml"), "exact", content="name = 'x'\ndebug = true\n", disk="changed")


@scenario
def edit_chain_no_original(t: Tree) -> None:
    s = t.session()
    t.disk_file(s.abs("m.py"), "a = 1\nb = 2\n", world=True)
    s.read("m.py")
    s.edit("m.py", "a = 1", "a = 10", original=False)
    s.edit("m.py", "b = 2", "b = 20", original=False)
    t.disk_file(s.abs("m.py"), "a = 10\nb = 20\n")
    t.expect(s.abs("m.py"), "exact", content="a = 10\nb = 20\n", disk="match")


@scenario
def edit_replace_all(t: Tree) -> None:
    s = t.session()
    s.write("r.txt", "x x\nx\n")
    s.edit("r.txt", "x", "y", replace_all=True, original=False)
    t.expect(s.abs("r.txt"), "exact", content="y y\ny\n", disk="missing")


@scenario
def edit_old_string_missing(t: Tree) -> None:
    s = t.session()
    s.write("a.txt", "alpha\n")
    # changed outside Claude (not logged); the logged edit's old_string isn't in known state
    s.edit("a.txt", "beta", "gamma", original=False, before="beta\n")
    t.expect(s.abs("a.txt"), "exact", content="alpha\n", disk="missing", last_quality="unknown")
    # edit of a file never seen in full, no originalFile
    s.edit("b.txt", "one", "two", original=False, before="one\n")
    t.expect(s.abs("b.txt"), None, disk="missing", last_quality="unknown")


@scenario
def edit_user_modified(t: Tree) -> None:
    s = t.session()
    s.write("u.py", "x = 1\n")
    s.edit("u.py", "x = 1", "x = 2", original=False, user_modified="x = 3")
    t.expect(
        s.abs("u.py"),
        "exact",
        content="x = 3\n",
        disk="missing",
        note="R2: userModified -> structuredPatch, not input strings",
    )


@scenario
def edit_on_partial(t: Tree) -> None:
    s = t.session()
    t.disk_file(s.abs("p.txt"), "".join(f"l{i}\n" for i in range(1, 11)))
    s.read("p.txt", offset=3, limit=2)
    s.edit("p.txt", "l3", "L3", original=False)
    t.expect(
        s.abs("p.txt"), "partial", disk="changed", known_lines=[[3, 4]], last_quality="unknown"
    )


@scenario
def errored_tools(t: Tree) -> None:
    s = t.session()
    s.write("err_write.py", "x\n", error="Error: EACCES: permission denied")
    s.edit(
        "err_edit.py",
        "a",
        "b",
        is_error=False,
        error="<tool_use_error>File has not been read yet.</tool_use_error>",
    )
    s.read("err_read.py", error="Error: File does not exist.")
    t.absent(s.abs("err_write.py"))
    t.absent(s.abs("err_edit.py"))
    t.absent(s.abs("err_read.py"))
    s.write("ok.py", "ok\n")
    s.edit(
        "ok.py",
        "ok",
        "nope",
        error="<tool_use_error>String to replace not found in file.</tool_use_error>",
    )
    t.expect(s.abs("ok.py"), "exact", content="ok\n", disk="missing")


@scenario
def legacy_write_errored(t: Tree) -> None:
    s = t.session(version="2.1.319")
    s.write(
        "legacy.py",
        "x\n",
        legacy=True,
        is_error=False,
        error="<tool_use_error>InputValidationError: file_path is required</tool_use_error>",
    )
    t.absent(s.abs("legacy.py"))


@scenario
def unconfirmed_tool_use(t: Tree) -> None:
    s = t.session()
    s.write("c.py", "v1\n")
    s.write("c.py", "v2\n", result=False)  # session killed before the result came back
    t.expect(s.abs("c.py"), "exact", content="v1\n", disk="missing", last_confirmed=False)
    s.write("only_unconfirmed.py", "x\n", result=False)
    t.expect(s.abs("only_unconfirmed.py"), None, disk="missing", last_confirmed=False)


@scenario
def multi_edit(t: Tree) -> None:
    s = t.session()
    s.write("me.py", "a = 1\nb = 2\n")
    s.multi_edit("me.py", [("a = 1", "a = 3"), ("b = 2", "b = 4")])
    t.expect(
        s.abs("me.py"), "exact", content="a = 3\nb = 4\n", disk="missing", unverified_shape=True
    )


@scenario
def notebook_edit(t: Tree) -> None:
    s = t.session()
    nb = (
        json.dumps(
            {
                "cells": [
                    {
                        "id": "c1",
                        "cell_type": "code",
                        "source": "1+1",
                        "metadata": {},
                        "outputs": [],
                    }
                ],
                "nbformat": 4,
                "nbformat_minor": 5,
                "metadata": {},
            },
            indent=1,
        )
        + "\n"
    )
    s.write("n.ipynb", nb)
    s.notebook_edit("n.ipynb", "c1", "2+2")
    t.expect(
        s.abs("n.ipynb"),
        "exact",
        content=nb,
        disk="missing",
        last_quality="unknown",
        last_source="NotebookEdit",
        unverified_shape=True,
    )


# --- Read -------------------------------------------------------------------


@scenario
def read_full(t: Tree) -> None:
    s = t.session()
    t.disk_file(s.abs("r.py"), "def f():\n    return 1\n")
    s.read("r.py")
    t.expect(s.abs("r.py"), "exact", content="def f():\n    return 1\n", disk="match")


@scenario
def read_ranged(t: Tree) -> None:
    s = t.session()
    t.disk_file(s.abs("big.txt"), "".join(f"line {i}\n" for i in range(1, 11)), world=True)
    s.read("big.txt", offset=3, limit=2)
    (t.disk / "proj" / "big.txt").unlink()
    t.expect(s.abs("big.txt"), "partial", disk="missing", known_lines=[[3, 4]])


@scenario
def read_image(t: Tree) -> None:
    s = t.session()
    s.read_image("logo.png", b"\x89PNG\r\n\x1a\nfixture")
    t.expect(s.abs("logo.png"), None, disk="missing", binary=True)


def _old_subagent_read(t: Tree, fmt: str, reminder: bool = False) -> None:
    s = t.session()
    sub = s.subagent(version="2.1.326")
    t.files[canon(sub.abs("old.py"))] = "x = 1\ny = 2\n"
    sub.read("old.py", fmt=fmt, reminder=reminder)
    t.expect(sub.abs("old.py"), "exact", content="x = 1\ny = 2\n", disk="missing")


@scenario
def read_fallback_tab(t: Tree) -> None:
    _old_subagent_read(t, "tab")


@scenario
def read_fallback_arrow(t: Tree) -> None:
    _old_subagent_read(t, "arrow")


@scenario
def read_fallback_long(t: Tree) -> None:
    s = t.session()
    sub = s.subagent(version="2.1.326")
    text = "\n".join(f"row {i}" for i in range(1, 2101))  # >= 2000 lines: never full (R5)
    t.files[canon(sub.abs("long.txt"))] = text
    sub.read("long.txt")
    t.expect(sub.abs("long.txt"), "partial", disk="missing", known_lines=[[1, 2100]])


@scenario
def read_system_reminder(t: Tree) -> None:
    s = t.session()
    t.files[canon(s.abs("main.py"))] = "print('m')\n"
    s.read("main.py", reminder=True)
    t.expect(s.abs("main.py"), "exact", content="print('m')\n", disk="missing")
    sub = s.subagent(version="2.1.326")
    t.files[canon(sub.abs("sub.py"))] = "print('s')\n"
    sub.read("sub.py", reminder=True)
    t.expect(sub.abs("sub.py"), "exact", content="print('s')\n", disk="missing")


# --- sidechains ---------------------------------------------------------------


@scenario
def subagent_layouts(t: Tree) -> None:
    s = t.session()
    a = s.subagent(layout="subagents")
    a.write("from_sub.py", "sub = 1\n")
    b = s.subagent(layout="workflow", workflow="wf-review")
    b.write("from_wf.py", "wf = 1\n")
    b.decoy_journal("journal_decoy.py")
    t.expect(s.abs("from_sub.py"), "exact", content="sub = 1\n", disk="missing")
    t.expect(s.abs("from_wf.py"), "exact", content="wf = 1\n", disk="missing")


# --- file-history -------------------------------------------------------------


@scenario
def file_history(t: Tree) -> None:
    s = t.session()
    mid = s.snapshot(
        {"fh/a.txt": "backup a\n", "fh/new.txt": None, "fh/gone.txt": "lost\n"},
        missing_blob=("fh/gone.txt",),
    )
    s.delta("fh/d.txt", "delta d\n", mid)
    t.expect(s.abs("fh/a.txt"), "exact", content="backup a\n", disk="missing")
    t.absent(s.abs("fh/new.txt"))  # only "did not exist yet": nothing to list (FT#9)
    t.absent(s.abs("fh/gone.txt"))  # missing blob: counted by doctor, no event
    t.expect(s.abs("fh/d.txt"), "exact", content="delta d\n", disk="missing")


@scenario
def file_history_overrides(t: Tree) -> None:
    s = t.session()
    s.write("o.txt", "from claude\n")
    s.snapshot({"o.txt": "changed by user\n"})  # blob is disk truth at backupTime (R2)
    t.expect(s.abs("o.txt"), "exact", content="changed by user\n", disk="missing")


# --- Bash ---------------------------------------------------------------------


@scenario
def bash_rm(t: Tree) -> None:
    s = t.session()
    s.write("a.py", "a\n")
    s.write("b.py", "b\n")
    s.bash("rm a.py", effects={"a.py": None})
    s.bash("rm -f b.py", name="bash", effects={"b.py": None})  # lowercase tool name
    t.expect(
        s.abs("a.py"), "exact", content="a\n", disk="missing", removed_by="Bash rm", stale_by=None
    )
    t.expect(s.abs("b.py"), "exact", content="b\n", disk="missing", removed_by="Bash rm")


@scenario
def bash_rm_r(t: Tree) -> None:
    s = t.session()
    s.write("src/a.py", "a\n")
    s.write("src/deep/b.py", "b\n")
    s.bash("rm -rf src/")
    t.expect(s.abs("src/a.py"), "exact", content="a\n", disk="missing", removed_by="Bash rm")
    t.expect(s.abs("src/deep/b.py"), "exact", content="b\n", disk="missing", removed_by="Bash rm")


@scenario
def bash_errored_rm(t: Tree) -> None:
    s = t.session()
    s.write("x.txt", "x\n")
    s.bash("rm x.txt && false", is_error=True, stderr="")  # R1: the rm still ran
    t.expect(s.abs("x.txt"), "exact", content="x\n", disk="missing", removed_by="Bash rm")


@scenario
def bash_mv(t: Tree) -> None:
    s = t.session()
    s.write("old.py", "moved\n")
    s.bash("mv old.py new.py", effects={"old.py": None, "new.py": "moved\n"})
    t.disk_file(s.abs("new.py"), "moved\n")
    t.expect(
        s.abs("old.py"),
        "exact",
        content="moved\n",
        disk="missing",
        removed_by="Bash mv",
        moved_to=s.abs("new.py"),
    )
    t.expect(s.abs("new.py"), "exact", content="moved\n", disk="match")


@scenario
def bash_mv_into_dir(t: Tree) -> None:
    s = t.session()
    s.write("a.py", "a\n")
    s.write("b.py", "b\n")
    s.bash("mv a.py out")  # R7: `out` may be a file or a dir -> destination unknown
    s.bash("mv b.py out2/")  # trailing slash: clearly out2/b.py
    t.expect(s.abs("a.py"), "exact", content="a\n", disk="missing", removed_by="Bash mv")
    t.absent(s.abs("out/a.py"))
    t.expect(
        s.abs("b.py"),
        "exact",
        content="b\n",
        disk="missing",
        removed_by="Bash mv",
        moved_to=s.abs("out2/b.py"),
    )
    t.expect(s.abs("out2/b.py"), "exact", content="b\n", disk="missing")


@scenario
def bash_cp(t: Tree) -> None:
    s = t.session()
    s.write("a.cfg", "k=v\n")
    s.bash("cp a.cfg b.cfg")
    t.expect(s.abs("a.cfg"), "exact", content="k=v\n", disk="missing")
    t.expect(s.abs("b.cfg"), "exact", content="k=v\n", disk="missing")


@scenario
def bash_sed_i(t: Tree) -> None:
    s = t.session()
    s.write("s.txt", "foo\n")
    s.bash("sed -i '' 's/foo/bar/' s.txt", effects={"s.txt": "bar\n"})
    t.disk_file(s.abs("s.txt"), "bar\n")
    t.expect(
        s.abs("s.txt"),
        "exact",
        content="foo\n",
        disk="changed",
        last_quality="unknown",
        stale_by="Bash (untracked write)",
    )


@scenario
def stale_then_rewritten(t: Tree) -> None:
    s = t.session()
    s.write("r.txt", "one\n")
    s.bash("sed -i '' 's/one/two/' r.txt", effects={"r.txt": "two\n"})
    s.write("r.txt", "three\n")  # a later exact state clears staleness
    s.write("k.txt", "keep\n")
    s.bash("rm k.txt", effects={"k.txt": None})  # removal is not staleness
    t.expect(s.abs("r.txt"), "exact", content="three\n", disk="missing", stale_by=None)
    t.expect(
        s.abs("k.txt"),
        "exact",
        content="keep\n",
        disk="missing",
        removed_by="Bash rm",
        stale_by=None,
    )


@scenario
def bash_var_operand(t: Tree) -> None:
    s = t.session()
    s.write("v.txt", "a\n")
    s.write("w.txt", "b\n")
    s.bash("F=v.txt; sed -i '' 's/a/b/' \"$F\"", effects={"v.txt": "b\n"})
    s.bash("export G=w.txt && rm ${G}", effects={"w.txt": None})
    t.expect(s.abs("v.txt"), "exact", content="a\n", disk="missing", last_quality="unknown")
    t.expect(s.abs("w.txt"), "exact", content="b\n", disk="missing", removed_by="Bash rm")


@scenario
def bash_git_merge(t: Tree) -> None:
    s = t.session()
    s.write("m.py", "m\n")
    s.write("pkg/n.py", "n\n")
    s.bash("git merge --no-ff feature")
    for f, c in (("m.py", "m\n"), ("pkg/n.py", "n\n")):
        t.expect(s.abs(f), "exact", content=c, disk="missing", last_quality="unknown")


@scenario
def bash_package_manager(t: Tree) -> None:
    s = t.session()
    s.write("package.json", "{}\n")
    s.write("other.json", "{}\n")
    s.bash("npm install left-pad")
    t.expect(s.abs("package.json"), "exact", content="{}\n", disk="missing", last_quality="unknown")
    t.expect(s.abs("other.json"), "exact", content="{}\n", disk="missing", last_quality="exact")


@scenario
def bash_edit_diff(t: Tree) -> None:
    s = t.session()
    s.write("d.txt", "one\ntwo\n")
    s.bash(
        "sed -i '' 's/two/2/' d.txt",
        edit_diff={"d.txt": ("one\ntwo\n", "one\n2\n")},
        effects={"d.txt": "one\n2\n"},
    )
    t.expect(s.abs("d.txt"), "exact", content="one\n2\n", disk="missing")


@scenario
def bash_redirect(t: Tree) -> None:
    s = t.session()
    s.write("f.txt", "orig\n")
    s.bash("echo hi > f.txt", effects={"f.txt": "hi\n"})
    t.expect(s.abs("f.txt"), "exact", content="orig\n", disk="missing", last_quality="unknown")


@scenario
def bash_heredoc_quoted(t: Tree) -> None:
    s = t.session()
    s.bash("cat > h.sh <<'EOF'\necho $HOME\nEOF", effects={"h.sh": "echo $HOME\n"})
    t.expect(
        s.abs("h.sh"), "exact", content="echo $HOME\n", disk="missing", last_source="Bash heredoc"
    )


@scenario
def bash_heredoc_unquoted(t: Tree) -> None:
    s = t.session()
    s.bash("cat > u.sh <<EOF\necho $HOME\nEOF")
    t.expect(s.abs("u.sh"), None, disk="missing", last_quality="unknown")


@scenario
def bash_heredoc_errored(t: Tree) -> None:
    s = t.session()
    s.bash("cat > e.sh <<'EOF'\necho hi\nEOF\nfalse", is_error=True)  # R1: heredoc -> unknown
    t.expect(s.abs("e.sh"), None, disk="missing", last_quality="unknown")


@scenario
def bash_cd_rm(t: Tree) -> None:
    s = t.session()
    s.write("sub/x.txt", "x\n")
    s.bash("cd sub && rm x.txt")
    t.expect(s.abs("sub/x.txt"), "exact", content="x\n", disk="missing", removed_by="Bash rm")


@scenario
def bash_git_checkout(t: Tree) -> None:
    s = t.session()
    s.write("g.py", "mine\n")
    s.bash("git checkout -- g.py", effects={"g.py": None})
    t.expect(s.abs("g.py"), "exact", content="mine\n", disk="missing", last_quality="unknown")


@scenario
def bash_inline_script(t: Tree) -> None:
    s = t.session()
    s.write("a.py", "x = 1\n")
    s.bash("python3 - <<'PY'\np = 'a.py'\ns = open(p).read()\nopen(p, 'w').write(s * 2)\nPY")
    t.expect(s.abs("a.py"), "exact", content="x = 1\n", disk="missing", last_quality="unknown")


@scenario
def bash_stale_hint(t: Tree) -> None:
    s = t.session()
    s.write("w.py", "w\n")
    # staleReadFileStateHint shape is unverified (key seen 90x, value not recorded)
    s.bash("make build", extra_tur={"staleReadFileStateHint": f"{s.abs('w.py')} changed"})
    t.expect(
        s.abs("w.py"),
        "exact",
        content="w\n",
        disk="missing",
        last_quality="unknown",
        unverified_shape=True,
    )


@scenario
def edited_text_file(t: Tree) -> None:
    s = t.session()
    s.write("e.txt", "before\n")
    s.attachment(
        {
            "type": "edited_text_file",
            "filename": s.abs("e.txt"),
            "snippet": "1\tafter",
            "rereadEntry": {
                "contentHash": "0" * 16,
                "contentLength": 6,
                "timestamp": 1795000000000,
            },
        }
    )
    t.expect(s.abs("e.txt"), "exact", content="before\n", disk="missing", last_quality="unknown")


# --- paths ------------------------------------------------------------------


@scenario
def relative_path(t: Tree) -> None:
    s = t.session()
    s.write("./pkg/../rel.py", "r\n")
    t.expect(s.abs("rel.py"), "exact", content="r\n", disk="missing")


@scenario
def private_tmp_alias(t: Tree) -> None:
    s = t.session(cwd="/private/tmp/unrm-fixture-proj")
    s.write("/private/tmp/unrm-fixture-proj/a.txt", "a\n")
    s.edit("/tmp/unrm-fixture-proj/a.txt", "a", "b", original=False)
    t.expect("/tmp/unrm-fixture-proj/a.txt", "exact", content="b\n", disk=None)


@scenario
def symlink_dir(t: Tree) -> None:
    real = t.disk / "real"
    real.mkdir()
    (t.disk / "link").symlink_to(real, target_is_directory=True)
    s = t.session(cwd=str(t.disk))
    s.write("link/a.txt", "one\n")
    t.files[canon(s.abs("real/a.txt"))] = "one\n"
    s.edit("real/a.txt", "one", "two", original=True)
    (real / "a.txt").write_bytes(b"two\n")  # no CRLF on Windows
    # R: realpath alias table dropped; lexical keys stay separate
    t.expect(s.abs("link/a.txt"), "exact", content="one\n", disk="changed")
    t.expect(s.abs("real/a.txt"), "exact", content="two\n", disk="match")


@scenario
def windows_path(t: Tree) -> None:
    s = t.session(cwd="C:\\Users\\x\\proj")
    s.write("C:\\Users\\x\\f.txt", "win\r\n")
    s.write("rel.txt", "r\n")
    t.expect("C:\\Users\\x\\f.txt", "exact", content="win\r\n", disk="missing")
    t.expect("C:\\Users\\x\\proj\\rel.txt", "exact", content="r\n", disk="missing")


@scenario
def hostile_paths(t: Tree) -> None:
    s = t.session(cwd="/work/proj")
    s.write("../../etc/passwd", "root:x:0:0\n")
    t.expect("/etc/passwd", "exact", content="root:x:0:0\n", disk=None, hostile=True)
    s.write("/work/proj/evil\x00.txt", "nul\n")
    t.absent("/work/proj/evil\x00.txt")


# --- records and ordering -----------------------------------------------------


@scenario
def missing_timestamp(t: Tree) -> None:
    s = t.session()
    s.write("t.py", "a = 1\n", ts=False)
    s.edit("t.py", "1", "2", original=False)
    t.expect(s.abs("t.py"), "exact", content="a = 2\n", disk="missing")


@scenario
def resumed_duplicates(t: Tree) -> None:
    s1 = t.session()
    s1.write("dup.py", "x=1\n")
    s1.edit("dup.py", "x=1", "x=11", original=False)  # applied twice would give x=111
    s2 = t.session(resume_from=s1)
    s2.edit("dup.py", "x=11", "x=12", original=False)
    t.expect(s1.abs("dup.py"), "exact", content="x=12\n", disk="missing")


@scenario
def api_blob_duplicates(t: Tree) -> None:
    s = t.session()
    s.write("b.py", "n=1\n")
    s.edit("b.py", "n=1", "n=11", original=False)
    s.api_blob()
    t.expect(s.abs("b.py"), "exact", content="n=11\n", disk="missing")


@scenario
def unknown_record_type(t: Tree) -> None:
    s = t.session()
    s.raw({"type": "mystery-record", "filePath": s.abs("ghost.py"), "sessionId": s.session_id})
    s.write("real.py", "r\n")
    t.absent(s.abs("ghost.py"))
    t.expect(s.abs("real.py"), "exact", content="r\n", disk="missing")


@scenario
def garbled_line(t: Tree) -> None:
    s = t.session()
    s.write("g1.py", "1\n")
    s.garbage('{"type":"assistant","message":{not json')
    s.garbage("\x7fELF binary-ish junk")
    s.write("g2.py", "2\n")
    t.expect(s.abs("g1.py"), "exact", content="1\n", disk="missing")
    t.expect(s.abs("g2.py"), "exact", content="2\n", disk="missing")


@scenario
def truncated_last_line(t: Tree) -> None:
    s = t.session()
    s.write("keep.py", "k\n")
    s.bash("ls")
    s.truncate_last()
    t.expect(s.abs("keep.py"), "exact", content="k\n", disk="missing")


# --- content ------------------------------------------------------------------

HUGE = "".join(f"{i:08d} the quick brown fox jumps over the lazy dog\n" for i in range(100_000))


@scenario
def huge_file(t: Tree) -> None:
    s = t.session()
    s.write("huge.txt", HUGE)  # ~5.4 MB
    t.expect(s.abs("huge.txt"), "exact", content=HUGE, disk="missing")


@scenario
def unicode_content(t: Tree) -> None:
    s = t.session()
    nfd = unicodedata.normalize("NFD", "café.md")
    body = "naïve 🦊 测试\n"
    s.write(nfd, body)
    t.disk_file(s.abs(nfd), body)
    t.expect(s.abs(nfd), "exact", content=body, disk="match")


@scenario
def crlf_content(t: Tree) -> None:
    s = t.session()
    s.write("w.bat", "a\r\nb\r\n")
    s.edit("w.bat", "a", "c", original=False)
    t.expect(s.abs("w.bat"), "exact", content="c\r\nb\r\n", disk="missing")


@scenario
def no_trailing_newline(t: Tree) -> None:
    s = t.session()
    s.write("n.txt", "no newline")
    s.read("n.txt")
    t.expect(s.abs("n.txt"), "exact", content="no newline", disk="missing")


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in SCENARIOS:
        print(
            "usage: python -m tests.fixtures.build <scenario> <out_dir>\n"
            + "\n".join(sorted(SCENARIOS))
        )
        return 2
    t = build(argv[0], Path(argv[1]))
    print(t.claude)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
