from __future__ import annotations

from unrm.engine.bash import parse

CWD = "/w/p"


def ops(cmd: str, cwd: str | None = CWD) -> list[tuple]:
    return parse(cmd, cwd).ops


def hard(cmd: str) -> list[tuple]:
    return [o for o in ops(cmd) if not (o[0] == "untracked" and o[2])]


def test_rm_operands_and_flags() -> None:
    assert ops("rm a.py") == [("rm", "/w/p/a.py", False)]
    assert ops("rm -rf src/ b") == [("rm", "/w/p/src", True), ("rm", "/w/p/b", True)]
    assert ops("rm -- -odd") == [("rm", "/w/p/-odd", False)]
    assert ops("rm 'with space.txt'") == [("rm", "/w/p/with space.txt", False)]
    assert ops("rm *.pyc") == [("rmglob", "/w/p/*.pyc", False)]


def test_unparseable_operands_are_counted() -> None:
    r = parse("rm $X", CWD)
    assert r.ops == [] and r.unparsed == 1
    assert parse("rm 'unbalanced", CWD).unparsed == 1
    assert parse("(cd x && rm y)", CWD).unparsed >= 1


def test_cd_chains() -> None:
    assert ops("cd sub && rm x.txt") == [("rm", "/w/p/sub/x.txt", False)]
    assert ops("cd /abs; cd ../b\nrm f") == [("rm", "/b/f", False)]
    assert parse("cd $D && rm f", CWD).ops == []  # cwd unknown -> relative operand unusable


def test_mv_into_dir_rules() -> None:
    assert ops("mv a.py out") == [("mv", ["/w/p/a.py"], "/w/p/out", None)]
    assert ops("mv b.py out2/") == [("mv", ["/w/p/b.py"], "/w/p/out2", True)]
    assert ops("mv a b d") == [("mv", ["/w/p/a", "/w/p/b"], "/w/p/d", True)]
    assert ops("mv -t d a") == [("mv", ["/w/p/a"], "/w/p/d", True)]
    assert ops("git mv -f x y") == [("mv", ["/w/p/x"], "/w/p/y", None)]
    assert ops("cp -r a b") == [("cp", ["/w/p/a"], "/w/p/b", None)]


def test_heredoc_extraction() -> None:
    assert ops("cat > h.sh <<'EOF'\necho $HOME\nEOF") == [
        ("heredoc", "/w/p/h.sh", "echo $HOME\n", True)
    ]
    assert ops('cat <<"X" > a\nl1\nl2\nX\nrm b') == [
        ("heredoc", "/w/p/a", "l1\nl2\n", True),
        ("rm", "/w/p/b", False),
    ]
    assert ops("cat > u.sh <<EOF\nx\nEOF") == [("heredoc", "/w/p/u.sh", "x\n", False)]
    assert ops("cat <<-'E' > t\n\tindented\n\tE") == [("heredoc", "/w/p/t", "indented\n", True)]
    # heredoc body text is never parsed as commands
    assert ops("cat > n <<'EOF'\nrm -rf /\nEOF") == [("heredoc", "/w/p/n", "rm -rf /\n", True)]


def test_redirects_and_catch_all() -> None:
    assert ops("echo hi > f.txt 2>&1") == [("untracked", "/w/p/f.txt", True)]
    assert ops("ls 2>/dev/null") == []
    assert ops("grep -n x a.py | head") == []
    assert ("untracked", "/w/p/s.txt", True) in ops("sed -i '' 's/a/b/' s.txt")
    assert ops("sed -n 1,2p s.txt") == []
    inline = ops("python3 - <<'PY'\nopen('a.py','w').write('x')\nPY")
    assert ("untracked", "/w/p/a.py", True) in inline
    assert ("untracked", "/w/p/g.py", True) in ops("git checkout -- g.py")
    assert ops("git status && git diff a.py") == []


def test_no_cwd() -> None:
    assert ops("rm /abs/x", None) == [("rm", "/abs/x", False)]
    assert parse("rm rel", None).unparsed == 1
    assert hard("echo ok") == []
