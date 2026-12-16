"""Static Bash command parser (design §2.5, R4, R7, §10 "Cut"). Nothing is executed or expanded.

parse() turns one Bash tool command into file operations on canonical paths:
  ("rm", path, recursive)          ("rmglob", pattern, recursive)
  ("mv"|"cp", srcs, dst, into, keep)  into: True = dst is a directory, None = decide at replay
                                   keep: -n/-i/-u/-l, an existing dst may keep its bytes
  ("heredoc", path, body, quoted)  `cat > f <<'EOF'` (only `cat`, one `>` target)
  ("untracked", path, soft)        some unknown write; soft = only matters if path is tracked
  ("tree", dir, sub)               repo-wide git `sub`: every tracked path under dir (soft)
  ("untrackedtree", path)          operand of an unknown command: path and all under it (soft)
  ("untrackedglob", pattern, rec)  soft untracked for tracked paths matching a glob
  ("anywhere", suffix, tree)       a relative target after a cd we couldn't follow: every tracked
                                   path ending in /suffix (and below it, if tree) is unknown (soft)
  ("script", script|None, dir)     a script ran in dir: replay taints what its known text names,
                                   or all of dir when the text is unknown (soft)
"""

from __future__ import annotations

import glob
import os
import posixpath
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from unrm.engine.paths import canon

Op = tuple[Any, ...]

_HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)\s*(?:'([^']*)'|\"([^\"]*)\"|\\?([A-Za-z_][\w.-]*))")
_FD = re.compile(r"(?<![\w$&>])\d+(?=>)")
# RT-31: match whole runs and filter in _fragments; a pattern that must find '.' or '/' inside a
# run retries every offset of a run without one (O(n^2))
_RUN = re.compile(r"[\w./~+@%-]+")
_GLOB = re.compile(r"[*?\[]")
_PATHLIKE = re.compile(r"[\w./~*?\[\]@%+,-]+")
_MAX_FRAGMENTS = 2000
_CWD_OPTS = frozenset(["--cwd", "--chdir", "--workdir", "--working-directory"])
_FIND_END = frozenset([";", "+", "\\;", "';'", '";"'])

READ_ONLY = frozenset(
    [
        "cat",
        "head",
        "tail",
        "less",
        "more",
        "grep",
        "egrep",
        "fgrep",
        "rg",
        "ls",
        "wc",
        "file",
        "stat",
        "diff",
        "cmp",
        "echo",
        "printf",
        "pwd",
        "which",
        "type",
        "true",
        "false",
        "test",
        "[",
        "sleep",
        "date",
        "whoami",
        "uname",
        "du",
        "df",
        "tree",
        "basename",
        "dirname",
        "realpath",
        "readlink",
        "uniq",
        "cut",
        "tr",
        "jq",
        "xxd",
        "od",
        "hexdump",
        "md5",
        "shasum",
        "sha256sum",
        "sha1sum",
        "md5sum",
        "column",
        "nl",
        "rev",
        "ps",
        "id",
        "hostname",
        "printenv",
        "cd",
        "exit",
        "pushd",
        "popd",
        "mkdir",
        "open",  # launchers: the app they start is an outside editor, not this command
        "xdg-open",
    ]
)
GIT_READ_ONLY = frozenset(
    [
        "diff",
        "log",
        "show",
        "status",
        "add",
        "commit",
        "branch",
        "rev-parse",
        "ls-files",
        "blame",
        "fetch",
        "remote",
        "config",
        "tag",
        "describe",
        "shortlog",
        "reflog",
        "grep",
        "push",
    ]
)
# Git subcommands that rewrite the working tree without naming the files they touch.
GIT_REPO_WIDE = frozenset(["merge", "rebase", "pull", "cherry-pick", "revert", "am", "switch"])
_PKG_VERBS = {
    "npm": {"install", "i", "add", "remove", "rm", "uninstall", "un", "update", "up", "ci"},
    "uv": {"add", "remove", "lock", "sync"},
    "poetry": {"add", "remove", "lock", "update"},
    "cargo": {"add", "remove", "rm", "update"},
}
for _pm in ("pnpm", "yarn", "bun"):
    _PKG_VERBS[_pm] = _PKG_VERBS["npm"]
MANIFESTS = (
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lockb",
    "pyproject.toml",
    "uv.lock",
    "poetry.lock",
    "Cargo.toml",
    "Cargo.lock",
)
_ASSIGN = re.compile(r"^([A-Za-z_]\w*)=(.*)$", re.S)
_VAR = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")
_KEYWORDS = frozenset(
    ["do", "done", "then", "else", "elif", "fi", "if", "while", "until", "esac", "!", "{", "}"]
)
_WRAPPERS = frozenset({"sudo", "command", "nohup", "time", "env", "exec", "builtin", "nice"})
# Launchers whose first operand is the real command: `uv run X`, `npx X`, `pnpm exec X`.
_RUNNERS = {
    "uv": "run",
    "poetry": "run",
    "pnpm": "exec",
    "npm": "exec",
    "uvx": "",
    "npx": "",
    "bunx": "",
    "pipx": "run",
}
_UV_OPTS = frozenset(["--with", "-p", "--python", "--project", "--directory", "--from"])
_VALUE_OPTS: dict[str, frozenset[str]] = {  # wrapper options that take a value
    "uv": _UV_OPTS | {"--package", "--extra", "--group", "--env-file", "--with-requirements"},
    "uvx": _UV_OPTS,
    "npx": frozenset(["-p", "--package"]),
    "npm": frozenset(["-p", "--package"]),
    "pipx": frozenset(["--spec"]),
    "timeout": frozenset(["-s", "--signal", "-k", "--kill-after"]),
    "nice": frozenset(["-n", "--adjustment"]),
    "sudo": frozenset(["-u", "-g", "--user", "--group"]),
    "env": frozenset(["-u", "--unset", "-C", "--chdir"]),
}
_INTERPRETERS = re.compile(r"^(?:python[\d.]*|node|bash|sh|zsh|ruby|tsx|deno)$")
_CODE_OPTS = frozenset(["-c", "-e", "--eval", "-m", "-p", "--print"])
# Write a tree without naming the files: taint every tracked path under the cwd.
_ALWAYS_TREE = frozenset(["make", "gmake", "pre-commit", "patch", "unzip"])
_FORMATTERS = frozenset(["black", "isort", "gofmt", "prettier", "eslint", "ruff", "autopep8"])
_READ_ONLY_TOOLS = frozenset(["mypy", "pyright", "pytest", "py.test", "py_compile", "compileall"])
# `python -m X` unwraps to X only for these, so X's own rule applies; any other module runs like a
# script (see _tree_writer). pip, venv, unittest, json.tool, http.server keep today's operand-only
# behaviour instead of tainting the whole cwd. None of them becomes read-only.
_PY_MODULES = (
    _READ_ONLY_TOOLS | _FORMATTERS | {"pip", "venv", "unittest", "json.tool", "http.server"}
)


@dataclass
class Parsed:
    ops: list[Op] = field(default_factory=list)
    unparsed: int = 0  # segments/operands we could not interpret


def _cut_heredocs(command: str) -> tuple[str, list[tuple[bool, str]]]:
    """Remove heredoc bodies. Returns the remaining script and [(quoted, body)] in order."""
    out: list[str] = []
    docs: list[tuple[bool, str]] = []
    pending: list[tuple[str, bool, bool]] = []  # (delimiter, quoted, strip_tabs)
    body: list[str] = []
    for line in command.split("\n"):
        if pending:
            delim, quoted, strip = pending[0]
            if (line.lstrip("\t") if strip else line) == delim:
                docs.append((quoted, "".join(x + "\n" for x in body)))
                body = []
                pending.pop(0)
            else:
                body.append(line.lstrip("\t") if strip else line)
            continue
        out.append(line)
        for m in _HEREDOC.finditer(line):
            quoted = m.group(2) is not None or m.group(3) is not None or "\\" in m.group(0)
            delim = next(g for g in m.groups()[1:] if g is not None)
            pending.append((delim, quoted, m.group(1) == "-"))
    for _ in pending:  # unterminated: bash reads to end of input
        docs.append((False, "".join(x + "\n" for x in body)))
        body = []
    return "\n".join(out), docs


_WORD = re.compile(  # (word | operator run | stray quote), leading blanks skipped
    r"""[ \t\r]*(?:((?:'[^']*'|"(?:\\.|[^"\\])*"|\\.|[^ \t\r\n'"\\;&|<>()]+)+)"""
    r"""|([;&|<>()\n]+)|([^ \t\r]))""",
    re.S,
)
_PIECE = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*"|\\.|[^'"\\]+""", re.S)
_DQ_ESC = re.compile(r"""\\([\\"$`\n])""")


def _unquote(word: str) -> str:
    if "'" not in word and '"' not in word and "\\" not in word:
        return word
    out = []
    for p in _PIECE.findall(word):
        if p[0] == "'":
            out.append(p[1:-1])
        elif p[0] == '"':
            out.append(_DQ_ESC.sub(lambda m: "" if m.group(1) == "\n" else m.group(1), p[1:-1]))
        elif p[0] == "\\":
            out.append("" if p[1:] == "\n" else p[1:])
        else:
            out.append(p)
    return "".join(out)


def _tokens(script: str) -> list[str] | None:
    """POSIX-style words and operator runs (;&|<>() and newline). None on unbalanced quotes."""
    out: list[str] = []
    for tok, op, bad in _WORD.findall(_FD.sub(" ", script)):
        if bad:
            return None
        if op:
            out.append(op)
        else:  # a quoted/escaped `\(` or `\;` stays raw so it is never read as an operator
            word = _unquote(tok)
            out.append(tok if _is_punct(word) else word)
    return out


_PUNCT = frozenset("();<>|&\n")


def _is_punct(tok: str) -> bool:
    return tok[:1] in _PUNCT and not tok.strip("();<>|&\n")


def _segments(tokens: list[str]) -> list[tuple[list[str], bool, str]]:
    """Split on && || ; | & newline. Returns (tokens, ok, parens): ok=False for a segment cut by a
    paren; parens = the `(` and `)` met since the previous segment began, in order."""
    segs: list[tuple[list[str], bool, str]] = []
    cur: list[str] = []
    ok = True
    comment = False
    parens = start = ""
    for tok in tokens:
        if comment:
            if "\n" in tok:
                comment = False
                tok = tok[tok.rindex("\n") :]  # a paren before the newline is comment text
            else:
                continue
        if _is_punct(tok):
            parens += "".join(c for c in tok if c in "()")
            if not tok.lstrip("&").startswith((">", "<")):
                if "(" in tok or ")" in tok:
                    ok = False
                if cur:
                    segs.append((cur, ok, start))
                cur, ok = [], "(" not in tok
                continue
        if not cur and tok.startswith("#"):
            comment = True
            continue
        if not cur:
            start, parens = parens, ""
        cur.append(tok)
    if cur:
        segs.append((cur, ok, start))
    return segs


@lru_cache(maxsize=1 << 16)  # the same operands recur across commands (~3x on real logs)
def _resolve(word: str, cwd: str | None) -> str | None:
    if "$" in word or "`" in word or not word:
        return None
    if word.startswith("~"):
        word = os.path.expanduser(word)
    return canon(word, cwd)


def parse(command: str, cwd: str | None) -> Parsed:
    res = Parsed()
    script, docs = _cut_heredocs(command)
    tokens = _tokens(script)
    if tokens is None:
        res.unparsed += 1
        for _, body in docs:
            _catch_all([], body, cwd, res)
        return res
    doc_i = 0
    env: dict[str, str] = {}  # plain VAR=literal assignments seen so far in this command
    dirs: list[str | None] = []  # this command's own pushd stack
    scopes: list[tuple[str | None, list[str | None]]] = []  # (cwd, dirs) saved at each open `(`
    # a case pattern's bare `)` and a function body's cd (runs when called) can't be placed
    sure = not any(t == "esac" or (_is_punct(t) and "()" in t) for t in tokens)
    first = cwd
    for seg, ok, parens in _segments(tokens):
        # RT-28: a subshell's cd/pushd ends at its `)`; a `)` with nothing open is ignored.
        for c in parens:
            if c == "(":
                scopes.append((cwd, dirs.copy()))
            elif scopes:
                cwd, dirs = scopes.pop()
        if not sure and cwd != first:  # once moved, the cwd stays unknown
            cwd = first = None
        words: list[str] = []
        redirects: list[tuple[str, str]] = []
        seg_docs: list[tuple[bool, str]] = []
        i = 0
        while i < len(seg):
            tok = seg[i]
            if _is_punct(tok):
                target = seg[i + 1] if i + 1 < len(seg) else ""
                i += 2
                if tok in ("<<", "<<-"):
                    if doc_i < len(docs):
                        seg_docs.append(docs[doc_i])
                        doc_i += 1
                elif ">" in tok and not (
                    tok in (">&", "<&") and (target.isdigit() or target == "-")
                ):
                    redirects.append((tok, target))
                continue
            words.append(tok)
            i += 1
        words = [_subst(w, env) for w in words]
        redirects = [(op, _subst(t, env)) for op, t in redirects]
        if ok:
            _assignments(words, env)
        # an unknown cwd resolves against a placeholder folder, so its targets can be relocated
        nxt = _command(words, redirects, seg_docs, cwd or _LOST, ok, res, dirs)
        cwd = None if nxt is None or _lost_suffix(nxt) is not None else nxt
    _relocate(res)
    return res


# bug 3 (T-261215-d9y-05): a stand-in for a cwd we can't follow. Deep, so `..` stays inside it.
_LOST = "/__unrm_lost_cwd__/d1/d2/d3/d4/d5/d6/d7/d8"
_LOST_PARTS = _LOST.split("/")


def _lost_suffix(path: str) -> str | None:
    """The part of a placeholder-resolved path below the unknown folder ("" for the folder
    itself), or None for a real path."""
    parts = path.split("/")
    if len(parts) < 2 or parts[1] != _LOST_PARTS[1]:
        return None
    i = 0
    while i < min(len(parts), len(_LOST_PARTS)) and parts[i] == _LOST_PARTS[i]:
        i += 1
    return "/".join(parts[i:])


def _relocate(res: Parsed) -> None:
    """Turn ops on placeholder paths into soft "this name, in any folder" taints. A whole unknown
    folder (a script or tree writer run there) names nothing we can place: count it unparsed."""
    out: list[Op] = []
    for op in res.ops:
        k = op[0]
        if k in ("mv", "cp"):
            moved = [*op[1], op[2]]
            if not any(_lost_suffix(p) is not None for p in moved):
                out.append(op)
                continue
            for p in moved:
                suf = _lost_suffix(p)
                if suf is None:
                    out.append(("untrackedtree", p))
                elif suf:
                    out.append(("anywhere", suf, True))
                else:
                    res.unparsed += 1
            continue
        paths = [x for x in op[1:] if isinstance(x, str) and x.startswith("/")]
        sufs = [_lost_suffix(p) for p in paths]
        if all(x is None for x in sufs):
            out.append(op)
            continue
        suf = next(x for x in sufs if x is not None)
        tree = k == "untrackedtree" or (k == "rm" and op[2])
        # a whole tree only for a name that looks like a path: a bare `src` would hit every project
        if (
            k in ("rm", "heredoc", "untracked", "untrackedtree")
            and suf
            and (not tree or "/" in suf or "." in suf)
        ):
            out.append(("anywhere", suf, tree))
        else:  # globs, trees, scripts in an unknown folder
            res.unparsed += 1
    res.ops = out


def _subst(word: str, env: dict[str, str]) -> str:
    """$VAR / ${VAR} from env; unknown variables stay as-is (so the operand stays unparseable).
    shortcut: single-quoted '$X' is also substituted (quotes are gone by now), rare in practice."""
    if "$" not in word:
        return word
    return _VAR.sub(lambda m: env.get(m.group(1) or m.group(2), m.group(0)), word)


def _assignments(words: list[str], env: dict[str, str]) -> None:
    """Record `A=x`, `A=x B=y` and `export A=x` (not `A=x cmd`: that is the command's env only)."""
    rest = words[1:] if words[:1] == ["export"] else words
    pairs = [_ASSIGN.match(w) for w in rest]
    if not rest or not all(pairs):
        return
    for m in pairs:
        assert m is not None
        name, val = m.group(1), m.group(2)
        if "$" in val or "`" in val or not val:
            env.pop(name, None)
        else:
            env[name] = val


def _command(
    words: list[str],
    redirects: list[tuple[str, str]],
    docs: list[tuple[bool, str]],
    cwd: str | None,
    ok: bool,
    res: Parsed,
    dirs: list[str | None],
) -> str | None:
    """Interpret one simple command; returns the cwd for the next one."""
    while words and words[0] in _KEYWORDS:  # `do rm x`, `then cp a b`, `done`, `fi`
        words = words[1:]
    if words[:1] in (["for"], ["case"], ["select"]):  # `for f in a b`: a header, not a command
        words = []
    while words and re.match(r"^[A-Za-z_]\w*=", words[0]):
        words = words[1:]
    words, moved = _unwrap(words)
    if moved:  # bug 4: the shell handles redirects in its cwd; the command runs in the new folder
        inner = cwd
        for d in moved:
            inner = _resolve(d, inner) if inner else None
        _command([], redirects, [], cwd, ok, res, dirs)
        _command(words, [], docs, inner or _LOST, ok, res, dirs)
        return cwd
    name = posixpath.basename(words[0]) if words else ""

    heredoc_full = (
        name == "cat"
        and len(words) == 1
        and len(docs) == 1
        and len(redirects) == 1
        and redirects[0][0] in (">", ">|")
    )
    for _op, target in redirects:
        p = _resolve(target, cwd)
        if p is None:
            if target != "":
                res.unparsed += 1
            continue
        if p.startswith("/dev/"):
            continue
        if heredoc_full:
            res.ops.append(("heredoc", p, docs[0][1], docs[0][0]))
        elif name == "cat" and docs:
            res.ops.append(("untracked", p, False))  # unquoted/odd heredoc write: unknown content
        else:
            res.ops.append(("untracked", p, True))

    if name in ("cd", "pushd", "popd"):
        return _chdir(name, words[1:], cwd, dirs)
    if not ok:  # cut by a paren (`$(`, a subshell edge): only a known read-only command passes
        res.unparsed += 1
        if not _read_only(name, words):
            _taint_tree(name, words, cwd, res)
            _catch_all(_operands(name, words), "".join(b for _, b in docs), cwd, res)
        return cwd
    if not words or name == "export":
        return cwd
    if name == "git":
        rest = words[1:]
        outer = cwd  # `git -C dir` moves git only, not the shell
        while rest and rest[0].startswith("-"):
            if rest[0] == "-C" and len(rest) > 1:
                cwd = _resolve(rest[1], cwd)
                rest = rest[2:]
            else:
                rest = rest[1:]
        sub = rest[0] if rest else ""
        if _git_repo_wide(sub, rest[1:]):
            # shortcut: "the repo" = every tracked path under the command's cwd; a command run
            # in a subfolder misses the rest of the repo. Upgrade: find the repo root via logs.
            root = canon(cwd) if cwd else None
            if root is None:
                res.unparsed += 1
            else:
                res.ops.append(("tree", root, sub))
        elif sub == "mv":
            _mv_cp("mv", rest[1:], cwd, res)
        elif sub == "clean":  # named paths taint those trees; a dry or interactive run, nothing
            _catch_all(_git_clean(rest[1:]) or [], "", cwd, res)
        elif sub not in GIT_READ_ONLY and sub != "apply":  # `apply --check` only reads
            _catch_all(rest[1:], "", cwd, res)
        return outer
    verbs = _PKG_VERBS.get(name)
    sub = next((w for w in words[1:] if not w.startswith("-")), "")
    if name == "pip-compile" or (verbs and (sub in verbs or (name == "yarn" and not sub))):
        root = canon(cwd) if cwd else None
        if root is None:
            res.unparsed += 1
        else:
            base = root.rstrip("/")
            res.ops += [("untracked", f"{base}/{m}", True) for m in MANIFESTS]
            res.ops.append(("untrackedglob", glob.escape(base) + "/requirements*.txt", False))
    if name == "rm":
        _rm(words[1:], cwd, res)
    elif name in ("mv", "cp"):
        _mv_cp(name, words[1:], cwd, res)
    elif not _read_only(name, words):
        _taint_tree(name, words, cwd, res)
        body = "" if name == "cat" else "".join(b for _, b in docs)
        _catch_all(_operands(name, words), body, cwd, res)
    return cwd


def _taint_tree(name: str, words: list[str], cwd: str | None, res: Parsed) -> None:
    """A command that rewrites files under its cwd without naming them soft-taints that tree;
    a script file defers to replay, which may know the script's text."""
    if not words or not _tree_writer(name, words):
        return
    root = canon(cwd) if cwd else None
    if root is None:
        res.unparsed += 1
    elif root != "/":
        is_script = _INTERPRETERS.match(name) or "/" in words[0]
        script = _script_file(name, words, cwd)  # None: `-m mod`, or a path we can't expand
        res.ops.append(("script", script, root) if is_script else ("untrackedtree", root))


def _script_file(name: str, words: list[str], cwd: str | None) -> str | None:
    """The script a command runs (`python x.py`, `bash x.sh`, `./x.sh`), or None (`-m mod`)."""
    if not _INTERPRETERS.match(name):
        return _resolve(words[0], cwd) if "/" in words[0] else None
    args = words[1:]
    if name == "deno" and args[:1] == ["run"]:
        args = args[1:]
    for w in args:
        if w in _CODE_OPTS:
            return None
        if not w.startswith("-"):
            return _resolve(w, cwd)
    return None


def _chdir(name: str, args: list[str], cwd: str | None, dirs: list[str | None]) -> str | None:
    """RT-28: cd/pushd/popd. A move we can't follow gives None, so later relative targets stay
    unresolved instead of landing in the wrong folder."""
    if name == "popd" and not args and dirs:
        return dirs.pop()
    if name == "cd" and not args:
        return _resolve("~", None)
    t = args[0] if len(args) == 1 else "-"
    if name == "popd" or t[:1] in ("-", "+"):
        dirs.clear()
        return None
    if name == "pushd":
        dirs.append(cwd)
    if not t.startswith("~") or t == "~" or t.startswith("~/"):
        return _resolve(t, cwd)
    return None


def _unwrap(words: list[str]) -> tuple[list[str], list[str]]:
    """Strip `sudo`, `env A=1`, `timeout 60`, `nice -n 5`, `uv run`, `npx`, and `python -m X` -> X
    (only for X in _PY_MODULES). Also returns the folders the wrappers move the command into
    (`env -C dir`, `uv run --directory dir`), in order."""
    moved: list[str] = []
    while words:
        head = posixpath.basename(words[0])
        rest = words[1:]
        if head in _RUNNERS:
            verb = _RUNNERS[head]
            if verb:
                if not rest or rest[0] != verb:
                    return words, moved
                rest = rest[1:]
        elif head == "timeout":
            rest = _skip_opts(rest, head)[1:]  # the duration
        elif _INTERPRETERS.match(head) and head.startswith("python"):
            if rest[:1] != ["-m"] or len(rest) < 2 or rest[1] not in _PY_MODULES:
                return words, moved
            rest = rest[1:]
        elif head not in _WRAPPERS:
            return words, moved
        moved += _chdir_opts(rest, head)
        words = _skip_opts(rest, head)
    return words, moved


_CHDIR_OPTS = {"env": ("-C", "--chdir"), "uv": ("--directory",)}


def _chdir_opts(words: list[str], head: str) -> list[str]:
    """Folder values of a wrapper's own change-directory options, before its command."""
    flags = _CHDIR_OPTS.get(head, ())
    out: list[str] = []
    for i, w in enumerate(_opts_only(words, head)):
        if w in flags and i + 1 < len(words):
            out.append(words[i + 1])
        elif "=" in w and w.split("=", 1)[0] in flags:
            out.append(w.split("=", 1)[1])
    return out


def _opts_only(words: list[str], head: str) -> list[str]:
    return words[: len(words) - len(_skip_opts(words, head))]


def _skip_opts(words: list[str], head: str) -> list[str]:
    takes = _VALUE_OPTS.get(head, frozenset())
    i = 0
    while i < len(words) and (words[i].startswith("-") or "=" in words[i]):
        i += 2 if words[i] in takes else 1
    return words[i:]


def _operands(name: str, words: list[str]) -> list[str]:
    """Catch-all operands. An interpreter reads its script operand (it does not write it); a
    `go ./...` package pattern names the tree."""
    args = [w[:-4] or "." if w.endswith("/...") else w for w in words[1:]]
    if not _INTERPRETERS.match(name):
        return args
    if name == "deno" and args[:1] == ["run"]:
        args = args[1:]
    for i, w in enumerate(args):
        if w in _CODE_OPTS:
            return args
        if not w.startswith("-"):
            return args[:i] + args[i + 1 :]
    return args


_INSTALLED = re.compile(r"(?:^|/)(?:\.?venv|node_modules)/|/\.bin/|^/(?:usr|bin|sbin|opt)/")


def _tree_writer(name: str, words: list[str]) -> bool:
    """RT-20: commands that rewrite files under the cwd without naming them."""
    args = words[1:]
    sub = next((w for w in args if not w.startswith("-")), "")
    if name in _ALWAYS_TREE:
        return "--dry-run" not in args and "-l" not in args
    if name in ("npm", "pnpm", "yarn", "bun"):
        return sub == "run"
    if name == "tar":
        return bool(
            {"--extract", "--get"} & set(args)
            or (args and not args[0].startswith("-") and "x" in args[0])
            or any(w[:1] == "-" and w[1:2] != "-" and "x" in w for w in args)
        )
    if name == "cargo":
        return sub in ("fmt", "fix")
    if name == "gh":  # `gh pr checkout` switches the branch
        return "checkout" in args[:3] or "sync" in args[:3]
    if name == "go":
        return sub in ("fmt", "generate")
    if name in _FORMATTERS:  # unless a path is named (narrower); `-l 100`, `--select I` aren't
        return not any(("/" in w or "." in w) and not w.startswith("-") for w in args)
    if _INTERPRETERS.match(name):  # a script file or `-m module` may write anything under the cwd
        return "-m" in args or len(_operands(name, words)) < len(args)  # _operands drops the script
    # a program run by path (`./fmt.sh`, `bin/gen`) is a script too, unless it is an installed
    # tool (`.venv/bin/pytest`, `/usr/bin/time`): that one is judged by its name like any other
    return "/" in words[0] and not _INSTALLED.search(words[0])


def _git_repo_wide(sub: str, args: list[str]) -> bool:
    if sub in GIT_REPO_WIDE:
        return True
    if sub == "stash":  # plain/push/save revert the working tree, pop/apply rewrite it
        return not args or args[0].startswith("-") or args[0] in ("push", "save", "pop", "apply")
    if sub == "apply":  # RT-20: patches files without naming them on the command line
        return not {"--check", "--stat", "--numstat", "--summary"} & set(args)
    if sub == "reset":
        return "--hard" in args
    if sub == "checkout":  # `checkout <branch>`; `checkout -- f` / `checkout -b new` name no files
        ops = [a for a in args if not a.startswith("-")]
        return "--" not in args and not (args[:1] in (["-b"], ["-B"]) and len(ops) == 1)
    if sub == "clean":  # bare `git clean -fd` names no files, so it covers every path under the cwd
        return _git_clean(args) == []
    return False


_GIT_CLEAN_LONG = (
    "--quiet",
    "--dry-run",
    "--force",
    "--interactive",
    "--exclude",
    "--pathspec-from-file",
    "--pathspec-file-nul",
    "--no-quiet",
    "--no-dry-run",
    "--no-force",
    "--no-interactive",
)


def _git_clean(args: list[str]) -> list[str] | None:
    """git clean path operands, or None for a dry or interactive run (it removes nothing)."""
    paths: list[str] = []
    on: set[str] = set()  # "n" dry run, "i" interactive: the last flag for each one wins
    unsure = False
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            return None if on else [] if unsure else paths + args[i:]
        name, eq, _ = a.partition("=")
        # git takes any unique prefix of a long option (`--dry`, `--excl`); an unknown or
        # ambiguous word matches nothing, so it counts as a real clean (the safe side)
        hit = [o for o in _GIT_CLEAN_LONG if o.startswith(name)] if name.startswith("--") else []
        opt = hit[0] if len(hit) == 1 else ""
        if eq and opt != "--exclude":
            opt = ""  # `--dry-run=x` is a git error, not a dry run: keep tainting
        if opt in ("--dry-run", "--interactive"):
            on.add("n" if opt == "--dry-run" else "i")
        elif opt in ("--no-dry-run", "--no-interactive"):
            on.discard("n" if opt == "--no-dry-run" else "i")
        elif opt in ("--exclude", "--pathspec-from-file") and not eq:
            i += 1  # the value is a pattern/file, not a target
        elif a.startswith("--"):
            unsure = unsure or not opt  # its value may be read as a target: taint it all
        elif a.startswith("-"):
            # `-e` takes a value: the rest of the cluster or the next word
            flags, e, val = a[1:].partition("e")
            on |= set(flags) & {"n", "i"}
            i += 1 if e and not val else 0
        else:
            paths.append(a)
    return None if on else [] if unsure else paths


def _read_only(name: str, words: list[str]) -> bool:
    """R4's list of commands that never write files (with their write flags excluded)."""
    args = words[1:]
    if "--version" in args or "--help" in args:
        return True
    fix = any(w.startswith(("--fix", "--unsafe-fixes", "--write")) or w == "-w" for w in args)
    sub = next((w for w in args if not w.startswith("-")), "")
    if name in _READ_ONLY_TOOLS or (name == "tsc" and "--noEmit" in args):
        return True
    if name == "unrm":  # only an in-place restore writes where its operands point
        return not ("restore" in args and "--in-place" in args)
    if name == "ruff":
        return (sub == "check" and not fix) or (
            sub == "format" and bool({"--check", "--diff"} & set(args))
        )
    if name in ("eslint", "prettier"):
        return not fix and (name == "eslint" or bool({"--check", "-c"} & set(args)))
    if name in ("black", "isort"):
        return bool({"--check", "--diff", "--check-only"} & set(args))
    if name == "cargo":
        return sub in ("check", "test", "clippy", "build") and not fix
    if name == "go":
        return sub in ("vet", "test", "build", "list", "version", "env")
    if name == "gh":  # GitHub CLI talks to the server; these few change local files
        return not {"checkout", "clone", "download", "sync"} & set(args[:3])
    if name == "node" and ("--check" in args or "-c" in args):
        return True
    if name == "sed":
        return not any(
            w.startswith("--in-place") or (w[:1] == "-" and w[1:2] != "-" and "i" in w)
            for w in words[1:]
        )
    if name == "awk":
        return "-i" not in words and "inplace" not in words
    if name == "find":  # read-only unless it deletes or runs a command that may write
        if "-delete" in words:
            return False
        for i, w in enumerate(words):
            if w in ("-exec", "-execdir", "-ok", "-okdir"):
                cmd = words[i + 1 :]
                end = next((j for j, x in enumerate(cmd) if x in _FIND_END), len(cmd))
                cmd = cmd[:end]
                if not cmd or not _read_only(posixpath.basename(cmd[0]), cmd):
                    return False
        return True
    return name in READ_ONLY


def _rm(args: list[str], cwd: str | None, res: Parsed) -> None:
    recursive, opts = False, True
    for w in args:
        if opts and w == "--":
            opts = False
        elif opts and w.startswith("-") and len(w) > 1:
            recursive |= w == "--recursive" or (w[1] != "-" and bool(set(w[1:]) & {"r", "R"}))
        else:
            p = _resolve(w, cwd)
            if p is None:
                res.unparsed += 1
            else:
                res.ops.append(("rmglob" if _GLOB.search(w) else "rm", p, recursive))


def _mv_cp(verb: str, args: list[str], cwd: str | None, res: Parsed) -> None:
    operands: list[str] = []
    target: str | None = None
    opts = True
    keep = False
    it = iter(args)
    for w in it:
        if opts and w == "--":
            opts = False
        elif opts and w in ("-t", "--target-directory"):
            target = next(it, None)
        elif opts and w.startswith("--target-directory="):
            target = w.split("=", 1)[1]
        elif opts and w.startswith("-") and len(w) > 1:
            if w in ("-S", "--suffix"):  # options taking a value
                next(it, None)
            # SE#1: -n/-i/-u/-l may leave an existing target as it was.
            # shortcut: a value glued to -S/-t (`-S.orig`) can match a letter and gives a needless
            # unknown (safe direction); parse clusters if that costs real exacts
            keep = keep or (
                w in ("--no-clobber", "--interactive", "--link")
                or w.startswith("--update")
                or (w[1] != "-" and bool(set(w[1:]) & set("niul")))
            )
        else:
            operands.append(w)
    explicit = target is not None
    if target is None:
        if len(operands) < 2:
            res.unparsed += 1
            return
        target, operands = operands[-1], operands[:-1]
    dst = _resolve(target, cwd)
    srcs = [_resolve(w, cwd) for w in operands]
    if dst is None or any(s is None for s in srcs) or any(_GLOB.search(w) for w in operands):
        res.unparsed += 1
        if dst is None:
            return
        # V-01/RT-18: a source we can't name still overwrote the destination (or files in it)
        res.ops.append(("untrackedtree", dst))
        if verb == "mv":  # and the sources we can name are gone or changed
            for w, s in zip(operands, srcs, strict=True):
                if s is not None:
                    glob_op = ("untrackedglob", s, True) if _GLOB.search(w) else None
                    res.ops.append(glob_op or ("untrackedtree", s))
        return
    into = True if (explicit or target.endswith("/") or len(srcs) > 1) else None
    res.ops.append((verb, srcs, dst, into, keep))


# a script that lists or walks folders, globs, or changes directory builds paths at run time
_DYNAMIC_PATHS = re.compile(
    r"glob|walk|iterdir|listdir|scandir|readdir|chdir|\bfind\b|\bcd\b|pushd|\*\.|/\*|\*\*"
    # bug 2: paths assembled from pieces: join(), Path / x, f"{d}/x", d + "/x", `${d}/x`, $D/x,
    # "%s" % x, "{}".format(x), and paths taken from arguments or the environment
    r"|join\(|\bPath\(|[)\w]\s+/\s+['\"\w(]|\{[^{}\n]*\}/|/\{|\$\{|\$\w+/"
    r"|\+\s*['\"`]/|/['\"`]\s*\+|%[sd]|\.format\(|argv|environ|getenv|process\.env|expanduser"
)


_GLOB_CALL = re.compile(
    r"""(?:\bPath\(\s*(['"])([^'"\n]*)\1\s*\)\s*\.)?(?:\bglob\.)?(r?glob|iglob)\(\s*(['"])([^'"\n]+)\4"""
)
_IMPORT_GLOB = re.compile(r"\bimport\s+glob\b|\bfrom\s+glob\s+import\b")


def script_paths(text: str, cwd: str) -> list[str] | None:
    """Paths a script's text names, resolved against the folder it ran in, or None when it may
    touch anything there (it names "." or builds paths at run time). shortcut: a path assembled
    from pieces (`d + "/x"`) is missed; upgrade by tracing string building if it costs exacts."""
    out: list[str] = []
    # a walk with a literal pattern (`Path('src').rglob('*.py')`, `glob.glob('**/*.md')`) names
    # every match: keep it as a pattern and judge the rest of the text without it
    for m in _GLOB_CALL.finditer(text):
        base = m.group(2) or "."
        pat = _resolve(posixpath.join(base, m.group(5)), cwd)
        if pat is not None:
            out.append(pat)
    text = _GLOB_CALL.sub(" ", _IMPORT_GLOB.sub(" ", text))
    if _DYNAMIC_PATHS.search(text):
        return None
    for w in _fragments(text)[:_MAX_FRAGMENTS]:
        if w in (".", "./"):
            return None
        w = w.strip(".,:;") if not w.startswith(".") else w.rstrip(",:;")
        p = _resolve(w, cwd) if w and w != ".." else None
        if p is not None and p != "/":
            out.append(p)
    return out


def _fragments(text: str) -> list[str]:
    """Path-like runs: maximal runs of the path class that contain '.' or '/'."""
    return [t for t in _RUN.findall(text) if "." in t or "/" in t]


_HOME = canon(os.path.expanduser("~")) or "/"


def _catch_all(words: list[str], body: str, cwd: str | None, res: Parsed) -> None:
    """R4: an unknown command may write any path it names; mark them (soft) untracked."""
    seen: set[str] = set()
    # RT-03: a plain operand may be a directory the command rewrites (`black src/`, `prettier
    # -w .`), so it taints every tracked path under it.
    # A bare home or root operand (`du -sh ~`) is far likelier read than rewritten whole, and
    # would mark every file unknown: counted unparsed instead.
    # shortcut: a script run by file (see _tree_writer) taints its cwd tree unless replay knows its
    # text; add read-only tools to _READ_ONLY_TOOLS when they cost real exacts.
    # The value of an option that only sets a working dir (`--cwd .`) is not a target tree.
    for i, w in enumerate(words):
        cwd_val = i > 0 and words[i - 1] in _CWD_OPTS
        p = None if w.startswith("-") or cwd_val else _resolve(w, cwd)
        if p is not None and (p == "/" or p == _HOME or _HOME.startswith(p.rstrip("/") + "/")):
            res.unparsed += 1
            continue
        if p is not None and p not in seen:
            seen.add(p)
            # RT-19: a glob operand taints the tracked paths it matches (and under them)
            # (only path-like words: `-c "print(a[0])"` code is not a glob)
            is_glob = _GLOB.search(w) and _PATHLIKE.fullmatch(w)
            res.ops.append(("untrackedglob", p, True) if is_glob else ("untrackedtree", p))
    frags = [f for w in words for f in _fragments(w)]
    for w in frags + _fragments(body)[:_MAX_FRAGMENTS]:
        w = w.strip(".,:;") if not w.startswith(".") else w.rstrip(",:;")
        if not w or w in (".", ".."):
            continue
        p = _resolve(w, cwd)
        if p is not None and p not in seen:
            seen.add(p)
            res.ops.append(("untracked", p, True))
