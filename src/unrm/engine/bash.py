"""Static Bash command parser (design §2.5, R4, R7, §10 "Cut"). Nothing is executed or expanded.

parse() turns one Bash tool command into file operations on canonical paths:
  ("rm", path, recursive)          ("rmglob", pattern, recursive)
  ("mv"|"cp", srcs, dst, into)     into: True = dst is a directory, None = decide at replay
  ("heredoc", path, body, quoted)  `cat > f <<'EOF'` (only `cat`, one `>` target)
  ("untracked", path, soft)        some unknown write; soft = only matters if path is tracked
"""

from __future__ import annotations

import os
import posixpath
import re
from dataclasses import dataclass, field
from typing import Any

from unrm.engine.paths import canon

Op = tuple[Any, ...]

_HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)\s*(?:'([^']*)'|\"([^\"]*)\"|\\?([A-Za-z_][\w.-]*))")
_FD = re.compile(r"(?<![\w$&>])\d+(?=>)")
_FRAGMENT = re.compile(r"[\w.~+@%-]*[./][\w./~+@%-]*")
_GLOB = re.compile(r"[*?\[]")
_MAX_FRAGMENTS = 2000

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
    ]
)
_WRAPPERS = frozenset({"sudo", "command", "nohup", "time", "env", "exec", "builtin"})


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


_WORD = re.compile(
    r"""(?:'[^']*'|"(?:\\.|[^"\\])*"|\\.|[^ \t\r\n'"\\;&|<>()]+)+|[;&|<>()\n]+|[ \t\r]+|(.)""",
    re.S,
)
_PIECE = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*"|\\.|[^'"\\]+""", re.S)
_DQ_ESC = re.compile(r"""\\([\\"$`\n])""")


def _unquote(word: str) -> str:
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
    for m in _WORD.finditer(_FD.sub(" ", script)):
        if m.group(1) is not None:
            return None
        tok = m.group(0)
        if tok[0] in " \t\r":
            continue
        out.append(tok if tok[0] in ";&|<>()\n" else _unquote(tok))
    return out


def _is_punct(tok: str) -> bool:
    return bool(tok) and all(c in "();<>|&\n" for c in tok)


def _segments(tokens: list[str]) -> list[tuple[list[str], bool]]:
    """Split on && || ; | & newline. Returns (tokens, ok); ok=False for subshell segments."""
    segs: list[tuple[list[str], bool]] = []
    cur: list[str] = []
    ok = True
    comment = False
    for tok in tokens:
        if comment:
            if "\n" in tok:
                comment = False
            else:
                continue
        if _is_punct(tok) and not tok.lstrip("&").startswith((">", "<")):
            if "(" in tok or ")" in tok:
                ok = False
            if cur:
                segs.append((cur, ok))
            cur, ok = [], "(" not in tok
            continue
        if not cur and tok.startswith("#"):
            comment = True
            continue
        cur.append(tok)
    if cur:
        segs.append((cur, ok))
    return segs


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
    for seg, ok in _segments(tokens):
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
        cwd = _command(words, redirects, seg_docs, cwd, ok, res)
    return res


def _command(
    words: list[str],
    redirects: list[tuple[str, str]],
    docs: list[tuple[bool, str]],
    cwd: str | None,
    ok: bool,
    res: Parsed,
) -> str | None:
    """Interpret one simple command; returns the cwd for the next one."""
    while words and re.match(r"^[A-Za-z_]\w*=", words[0]):
        words = words[1:]
    while words and words[0] in _WRAPPERS:
        words = words[1:]
        while words and (words[0].startswith("-") or "=" in words[0]):
            words = words[1:]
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

    if not ok:
        res.unparsed += 1
        _catch_all(words, "".join(b for _, b in docs), cwd, res)
        return cwd
    if not words:
        return cwd
    if name == "cd":
        if len(words) == 1 or words[1] in ("-", "~"):
            return _resolve("~", None) if len(words) == 1 or words[1] == "~" else None
        return _resolve(words[1], cwd)
    if name == "git":
        rest = words[1:]
        while rest and rest[0].startswith("-"):
            if rest[0] == "-C" and len(rest) > 1:
                cwd = _resolve(rest[1], cwd)
                rest = rest[2:]
            else:
                rest = rest[1:]
        sub = rest[0] if rest else ""
        if sub == "mv":
            _mv_cp("mv", rest[1:], cwd, res)
        elif sub not in GIT_READ_ONLY:
            _catch_all(rest[1:], "", cwd, res)
        return cwd
    if name == "rm":
        _rm(words[1:], cwd, res)
    elif name in ("mv", "cp"):
        _mv_cp(name, words[1:], cwd, res)
    elif not _read_only(name, words):
        body = "" if name == "cat" else "".join(b for _, b in docs)
        _catch_all(words[1:], body, cwd, res)
    return cwd


def _read_only(name: str, words: list[str]) -> bool:
    """R4's list of commands that never write files (with their write flags excluded)."""
    if name == "sed":
        return not any(
            w.startswith("--in-place") or (w[:1] == "-" and w[1:2] != "-" and "i" in w)
            for w in words[1:]
        )
    if name == "awk":
        return "-i" not in words and "inplace" not in words
    if name == "find":
        return not ({"-delete", "-exec", "-execdir", "-ok", "-okdir"} & set(words))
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
        return
    into = True if (explicit or target.endswith("/") or len(srcs) > 1) else None
    res.ops.append((verb, srcs, dst, into))


def _catch_all(words: list[str], body: str, cwd: str | None, res: Parsed) -> None:
    """R4: an unknown command may write any path it names; mark them (soft) untracked."""
    seen: set[str] = set()
    cands = [w for w in words if not w.startswith("-")]
    for w in words:
        cands += _FRAGMENT.findall(w)
    cands += _FRAGMENT.findall(body)[:_MAX_FRAGMENTS]
    for w in cands:
        w = w.strip(".,:;") if not w.startswith(".") else w.rstrip(",:;")
        if w in seen or not w or w in (".", ".."):
            continue
        seen.add(w)
        p = _resolve(w, cwd)
        if p is not None:
            res.ops.append(("untracked", p, True))
