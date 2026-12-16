from __future__ import annotations

from unrm.engine.bash import _HOME, parse

CWD = "/w/p"


def ops(cmd: str, cwd: str | None = CWD) -> list[tuple]:
    return parse(cmd, cwd).ops


def trees(cmd: str) -> list[tuple]:
    return [o[:2] for o in ops(cmd)]


def hard(cmd: str) -> list[tuple]:
    soft = ("untrackedtree", "script")
    return [o for o in ops(cmd) if not ((o[0] == "untracked" and o[2]) or o[0] in soft)]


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
    # cwd unknown: the relative operand could be any tracked file named f (bug 3)
    assert parse("cd $D && rm f", CWD).ops == [("anywhere", "f", False)]


def test_mv_into_dir_rules() -> None:
    assert ops("mv a.py out") == [("mv", ["/w/p/a.py"], "/w/p/out", None, False)]
    assert ops("mv b.py out2/") == [("mv", ["/w/p/b.py"], "/w/p/out2", True, False)]
    assert ops("mv a b d") == [("mv", ["/w/p/a", "/w/p/b"], "/w/p/d", True, False)]
    assert ops("mv -t d a") == [("mv", ["/w/p/a"], "/w/p/d", True, False)]
    assert ops("git mv -f x y") == [("mv", ["/w/p/x"], "/w/p/y", None, False)]
    assert ops("cp -r a b") == [("cp", ["/w/p/a"], "/w/p/b", None, False)]
    assert ops("cp -rn a b") == [("cp", ["/w/p/a"], "/w/p/b", None, True)]
    assert ops("cp -- -n b") == [("cp", ["/w/p/-n"], "/w/p/b", None, False)]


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
    assert ("untrackedtree", "/w/p/s.txt") in ops("sed -i '' 's/a/b/' s.txt")
    assert ops("sed -n 1,2p s.txt") == []
    inline = ops("python3 - <<'PY'\nopen('a.py','w').write('x')\nPY")
    assert ("untracked", "/w/p/a.py", True) in inline
    assert ("untrackedtree", "/w/p/g.py") in ops("git checkout -- g.py")
    assert ops("git status && git diff a.py") == []


def test_no_cwd() -> None:
    assert ops("rm /abs/x", None) == [("rm", "/abs/x", False)]
    assert parse("rm rel", None).ops == [("anywhere", "rel", False)]
    assert hard("echo ok") == []


def test_shell_variable_operands() -> None:
    assert hard('F=a.txt; rm "$F"') == [("rm", "/w/p/a.txt", False)]
    assert hard("export D=src && rm -r ${D}/x") == [("rm", "/w/p/src/x", True)]
    r = parse('rm "$NOPE"', CWD)
    assert r.ops == [] and r.unparsed == 1  # unknown var: counted, never dropped silently
    assert hard("F=$(pwd)/a; rm $F") == []  # non-literal value stays unknown


def test_repo_wide_git_commands() -> None:
    for cmd in (
        "git merge feature",
        "git pull",
        "git rebase main",
        "git stash pop",
        "git reset --hard HEAD~1",
        "git checkout main",
        "git switch dev",
        "git -C sub cherry-pick abc",
    ):
        assert ("tree", "/w/p/sub" if "-C" in cmd else "/w/p") in trees(cmd), cmd
    assert ("tree", "/w/p") not in trees("git checkout -- a.py")
    assert ("tree", "/w/p") not in trees("git stash list")
    assert ("tree", "/w/p") not in trees("git status")


def test_git_clean_flags() -> None:
    bare = [("tree", "/w/p", "clean")]
    for cmd in (
        "git clean -fd",
        "git clean -fdx",
        "git clean -ffdx",
        "git clean -xdf",
        "git clean -fd -e build",
        "git clean -fdebuild",
        "git clean -fde build",
        "git clean -fd --exclude build",
        "git clean -fd --exclude=build",
        "git clean -enode -f",
    ):
        assert ops(cmd) == bare, cmd
    assert ops("git -C sub clean -fd") == [("tree", "/w/p/sub", "clean")]
    for cmd in (
        "git clean -n",
        "git clean --dry-run -fdx",
        "git clean -nfd",
        "git clean -fdn src",
        "git clean -i",
        "git clean --interactive -fd",
        "git clean -n src",
    ):
        assert ops(cmd) == [], cmd
    assert ops("git clean -f src") == [("untrackedtree", "/w/p/src")]
    assert ops("git clean -fd -- src") == [("untrackedtree", "/w/p/src")]
    assert parse("git clean -fd", None).unparsed == 1


def test_git_clean_abbreviations() -> None:
    # git takes any unique prefix of a long option: these remove nothing
    for cmd in (
        "git clean --dry -fdx",
        "git clean --dry-r -fd",
        "git clean --dr src",
        "git clean --d -fd",
        "git clean --inter -fd",
        "git clean --i src",
    ):
        assert ops(cmd) == [], cmd
    # negations, other options and non-prefixes still clean
    for cmd in (
        "git clean --no-dry -fd",
        "git clean --no-inter -fd",
        "git clean --f -d",
        "git clean -fd --q",
        "git clean --n -fd",
        "git clean -fd --dry-run-x",
    ):
        assert ops(cmd) == [("tree", "/w/p", "clean")], cmd
    # an abbreviated --exclude is an option with a value, never a target
    for cmd in (
        "git clean -fd --excl build",
        "git clean -fd --e build",
        "git clean -fd --excl=build",
    ):
        assert ops(cmd) == [("tree", "/w/p", "clean")], cmd
    # the last dry-run / interactive flag wins; unrelated flags do not undo it
    for cmd in (
        "git clean -n -fd --no-dry-run",
        "git clean -n -fd --no-dry",
        "git clean --dry-run -fd --no-d",
        "git clean -i -fd --no-interactive",
        "git clean -n --no-dry-run --force",
    ):
        assert ops(cmd) == [("tree", "/w/p", "clean")], cmd
    assert ops("git clean --dry-run=x -fd") == [("tree", "/w/p", "clean")]
    for cmd in ("git clean --no-dry-run -n", "git clean -n --no-force -fd", "git clean -n --no-q"):
        assert ops(cmd) == [], cmd


def test_package_managers_touch_manifests() -> None:
    got = {o[1] for o in ops("npm install left-pad") if o[0] == "untracked"}
    assert {"/w/p/package.json", "/w/p/package-lock.json", "/w/p/yarn.lock"} <= got
    assert "/w/p/uv.lock" in {o[1] for o in ops("cd /w/p && uv add httpx")}
    assert "/w/p/Cargo.lock" in {o[1] for o in ops("cargo update")}
    assert ("untrackedglob", "/w/p/requirements*.txt", False) in ops("pip-compile")
    assert not any(o[1] == "/w/p/package.json" for o in ops("npm run build"))


def test_find_exec_and_mkdir_read_only() -> None:
    assert ops(r"find . -name '*.py' -exec grep -l x {} \;") == []
    assert ops("find src -type f -exec wc -l {} +") == []
    assert ops("mkdir -p src/new") == [] and ops("open -a Editor .") == []
    assert ("untrackedtree", "/w/p") in ops("find . -exec sed -i s/a/b/ {} +")
    assert ("untrackedtree", "/w/p") in ops(r"find . -name x -exec rm {} \;")
    assert ("untrackedtree", "/w/p") in ops("find . -delete")
    assert ops("find . -maxdepth 1 \\( -name a -o -name b \\) 2>/dev/null | head") == []
    assert ops("find . -exec grep -l x {} ';'") == []
    launch = ops("$TERM_APP new --cwd . --name x")
    assert ("untrackedtree", "/w/p") not in launch
    assert ("untrackedtree", "/w/p") in ops("prettier --write .")


def test_shell_keywords() -> None:
    assert ops("for f in src/*.py; do wc -l $f; done") == []
    assert ops("if [ -f a ]; then cat a; fi") == []
    assert ops("for f in a b; do rm x.txt; done") == [("rm", "/w/p/x.txt", False)]
    assert ("untrackedtree", "/w/p/src") in ops("if true; then black src; fi")
    assert ops("n=$(grep -rl x . | wc -l)") == []


# fix round 3 ---------------------------------------------------------------------------


def test_mv_cp_unresolved_source_taints_destination() -> None:
    # V-01 / RT-18: never drop the command when only a source is unknown
    for cmd in (
        'T=$(mktemp); jq . a.json > "$T" && mv "$T" a.json',
        'cp "$SRC" a.json',
        "cp /tmp/$x a.json",
        "cp nomatch*.json a.json",
    ):
        assert ("untrackedtree", "/w/p/a.json") in ops(cmd), cmd
    assert ("untrackedtree", "/w/p/out") in ops('mv "$A" b.txt out/')
    assert ("untrackedglob", "/w/p/*.log", True) in ops("mv *.log out/")


def test_glob_operands_of_writers_taint_matches() -> None:
    # RT-19
    assert ("untrackedglob", "/w/p/*.txt", True) in ops("sed -i 's/a/b/' *.txt")
    assert ("untrackedglob", "/w/p/src/*.py", True) in ops("perl -pi -e 's/a/b/' src/*.py")
    assert not any(
        o[0] != "untrackedglob" and o[1] == "/w/p/*.txt" for o in ops("sed -i 's/a/b/' *.txt")
    )


def test_operandless_tree_writers_taint_cwd() -> None:
    # RT-20
    for cmd in (
        "ruff format",
        "ruff check --fix",
        "black",
        "isort",
        "prettier --write",
        "npx prettier -w",
        "eslint --fix",
        "gofmt -w",
        "go fmt ./...",
        "cargo fmt",
        "make",
        "make fmt",
        "npm run lint -- --fix",
        "pnpm run build",
        "yarn run gen",
        "pre-commit run --all-files",
        "patch -p1 < fix.diff",
        "tar xzf b.tgz",
        "tar -xf b.tar",
        "unzip -o b.zip",
        "uvx ruff check --fix",
        "uv run --with x black",
        "timeout 60 make",
    ):
        assert ("untrackedtree", "/w/p") in ops(cmd), cmd
    assert ("untrackedtree", "/w/p") not in ops("black src/")  # a named path is narrower
    assert ("untrackedtree", "/w/p/src") in ops("black src/")
    assert ("untrackedtree", "/w/p") in ops("ruff check --fix --select I")
    assert ("rm", "/w/p/x", False) in ops("sudo -n rm x")
    assert ("rm", "/w/p/x", False) in ops("sudo -u bob rm x")
    assert ops("black --version") == []
    assert ops('gh pr create --title t --body "see src/a.py"') == []
    assert ops("git push origin main") == []
    assert ("untrackedtree", "/w/p") in ops("gh pr checkout 12")


def test_checkers_and_wrappers_are_read_only() -> None:
    for cmd in (
        "tsc --noEmit",
        "npx tsc --noEmit -p .",
        "ruff check src",
        "uv run ruff check .",
        "mypy src",
        "uv run mypy src",
        "pyright .",
        "pytest tests/",
        "python -m pytest -q tests",
        "uv run pytest tests",
        "eslint src",
        "pnpm exec eslint .",
        "cargo check",
        "cargo test",
        "cargo clippy",
        "go vet ./...",
        "go test ./...",
        "node --check a.js",
        "python -m py_compile a.py",
        "python3 -m compileall src",
        "timeout 30 pytest tests",
        "env A=1 mypy src",
        "nice -n 5 pytest tests",
        "time pytest tests",
        "poetry run pytest tests",
        "bunx tsc --noEmit",
        "python3 -m mypy src",
        "python --version",
        "python3 --help",
        "./node_modules/.bin/prettier --check .",
    ):
        assert ops(cmd) == [], cmd
    assert ops("cargo clippy --fix") != []
    assert ops("eslint --fix src") != []


def test_script_runs_taint_cwd_tree() -> None:
    # fix-plan #9 (SE#2): a script run by file may write anything under the cwd
    for cmd, script in (
        ("python x.py", "/w/p/x.py"),
        ("python3 -u x.py out.txt", "/w/p/x.py"),
        ("uv run python x.py", "/w/p/x.py"),
        ("node x.js", "/w/p/x.js"),
        ("bash x.sh", "/w/p/x.sh"),
        ("sh x.sh", "/w/p/x.sh"),
        ("ruby x.rb", "/w/p/x.rb"),
        ("timeout 60 python3 x.py", "/w/p/x.py"),
        ("./x.sh", "/w/p/x.sh"),
        ("./bin/tool", "/w/p/bin/tool"),
    ):
        got = ops(cmd)
        # replay decides: what the script's known text names, else the whole cwd tree
        assert ("script", script, "/w/p") in got, cmd
        assert not any(o[0] != "script" and o[1] == script for o in got), cmd
    assert ("untrackedtree", "/w/p/out.txt") in ops("python3 -u x.py out.txt")
    assert ("script", None, "/w/p") in ops("python3 -m tool")  # module text unknown: the tree
    assert ("script", None, "/w/p") in ops('"$TOOLS"/gen.sh')  # a path we can't expand
    assert ("script", "/w/p/sub/fix.py", "/w/p/sub") in ops("cd sub && python fix.py")
    r = parse("python fix.py", None)
    assert r.ops == [] and r.unparsed == 1
    # inline code keeps its own ops
    for cmd in ("python3 -c \"open('a.py','w')\"", "python3 - <<'PY'\nopen('a.py','w')\nPY"):
        got = ops(cmd)
        assert ("untracked", "/w/p/a.py", True) in got, cmd
        assert ("untrackedtree", "/w/p") not in got, cmd
    # known modules keep their own rule
    for cmd in (
        "python -m json.tool a.json",
        "python -m venv .venv",
        "python -m pip install x",
        "python -m unittest",
    ):
        assert ("untrackedtree", "/w/p") not in ops(cmd), cmd


def test_git_tree_op_names_subcommand() -> None:
    assert ("tree", "/w/p", "pull") in ops("git pull")
    assert ("tree", "/w/p", "stash") in ops("git stash")
    assert ("tree", "/w/p", "apply") in ops("git apply x.diff")
    assert ops("git apply --check x.diff") == []


def test_code_strings_are_not_globs() -> None:
    assert not any(o[0] == "untrackedglob" for o in ops('python3 -c "print(a[0])"'))


def test_cwd_moves_inside_one_command() -> None:  # RT-28
    assert ops("pushd sub >/dev/null && rm x && popd && rm y") == [
        ("rm", "/w/p/sub/x", False),
        ("rm", "/w/p/y", False),
    ]
    assert trees("(cd a; (cd b; rm f); rm g); rm h") == [
        ("untrackedtree", "/w/p/a/b/f"),
        ("untrackedtree", "/w/p/a/g"),
        ("rm", "/w/p/h"),
    ]
    assert ops("(cd sub; echo hi) > out.txt") == [("untracked", "/w/p/out.txt", True)]
    assert ops("git -C sub status && rm a.txt") == [("rm", "/w/p/a.txt", False)]
    assert ops("(cd sub\n# note (x)\ncat > f <<'EOF'\nz\nEOF\n)") == [
        ("heredoc", "/w/p/sub/f", "z\n", True)
    ]
    for cmd in (
        "cd $(git rev-parse --show-toplevel) && rm f",
        "cd ~root && rm f",
        "cd -P sub && rm f",
        "popd && rm f",
        "pushd && rm f",
        "(pushd sub; true); popd && rm f",
        "f() { cd sub; }; rm f",
        "(cd sub; case $x in y) ;; esac); rm f",
    ):
        r = parse(cmd, CWD)  # never placed on a real path; any tracked file named f is unknown
        assert r.ops == [("anywhere", "f", False)], (cmd, r.ops)
    assert ops("pushd $D && rm f && popd && rm g") == [
        ("anywhere", "f", False),
        ("rm", "/w/p/g", False),
    ]
    assert ops("cd $D && rm /abs/f") == [("rm", "/abs/f", False)]
    assert ops("case $x in y) rm f;; esac") == [("rm", "/w/p/f", False)]


def test_env_chdir_moves_only_the_command() -> None:
    # bug 4: `env -C dir cmd` runs cmd in dir; the shell's own redirects stay in the outer cwd
    assert ops("env -C sub rm a.txt") == [("rm", "/w/p/sub/a.txt", False)]
    assert ops("env --chdir=sub rm a.txt") == [("rm", "/w/p/sub/a.txt", False)]
    assert ops("env -C sub rm a.txt && rm b.txt") == [
        ("rm", "/w/p/sub/a.txt", False),
        ("rm", "/w/p/b.txt", False),
    ]
    assert ("untracked", "/w/p/out.txt", True) in ops("env -C sub ls > out.txt")
    assert ops("uv run --directory sub rm a.txt") == [("rm", "/w/p/sub/a.txt", False)]
    assert ops("env -C $D rm a.txt") == [("anywhere", "a.txt", False)]


def test_unrm_itself_and_bare_home_operands_do_not_taint() -> None:
    # newcomer test drive: `unrm restore --dry-run ~` marked every file under home unknown
    home = _HOME  # canonical form (forward slashes on Windows too)
    assert ops("unrm list --project ~") == []
    assert ops("unrm restore --dry-run ~") == []
    assert ops("unrm restore src --to /tmp/out") == []
    assert ("untrackedtree", "/w/p/src") in ops("unrm restore src --in-place --project .")
    assert ops("du -sh ~") == []  # an unknown tool reading all of home
    assert not any(o[0] == "untrackedtree" for o in ops("frobnicate /"))
    assert ("untrackedtree", f"{home}/proj") in ops("frobnicate ~/proj")
