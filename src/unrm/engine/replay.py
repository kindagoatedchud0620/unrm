"""Event model and the per-file state machine (design §2.3 with R1-R7).

States are immutable tuples: ("U",) unknown, ("A",) absent, ("E", text) exact,
("P", {line_no: text}, total_or_None, no_nl_line_or_None) partial (no_nl: the known last
line that has no trailing newline). Text is the file decoded as UTF-8 with
surrogateescape, so encode(text) gives back the exact bytes.

After run() records a draft it seals it: sealing stores size, sha256 and (for P) the known line
ranges on the draft. Unless the draft is its path's newest confirmed E or P, sealing cuts its
state to the kind letter alone, e.g. ("E",), so memory does not grow with edits x file size.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from fnmatch import translate
from pathlib import Path
from typing import Any

from unrm.engine.api import Origin, Source
from unrm.engine.bash import script_paths
from unrm.engine.paths import group_key, under

State = tuple[Any, ...]
UNKNOWN: State = ("U",)
ABSENT: State = ("A",)
OUTSIDE = "changed outside Claude before this edit"
_GLOB = re.compile(r"[*?\[]")


@dataclass(slots=True)
class Ev:
    kind: str
    path: str | None  # canonical key; None for multi-path ops
    source: Source
    data: Any = None
    ts: datetime | None = None  # the record's own time (Version.ts)
    origin: Origin | None = None
    confirmed: bool = True
    soft: bool = False  # only applies to paths already tracked
    command: str | None = None
    note: str | None = None
    warnings: tuple[str, ...] = ()
    ots: datetime | None = None  # ordering time: own or inherited from earlier in the transcript


@dataclass(slots=True)
class Draft:
    state: State
    ev: Ev
    source: Source
    note: str | None = None
    warnings: tuple[str, ...] = ()
    moved_to: str | None = None
    size: int | None = None
    sha256: str | None = None
    known: tuple[tuple[int, int], ...] = ()


@dataclass
class PathLog:
    display: str
    evs: list[Ev] = field(default_factory=list)
    drafts: list[Draft] = field(default_factory=list)
    state: State = UNKNOWN
    # originalFile text -> transcripts that started an edit from it
    bases: dict[str, set[Path]] = field(default_factory=dict)
    # the newest confirmed E and P draft: the only drafts that keep their state (best is one)
    held: dict[str, Draft] = field(default_factory=dict)


def enc(text: str) -> bytes:
    return text.encode("utf-8", "surrogateescape")


def dec(data: bytes) -> str:
    return data.decode("utf-8", "surrogateescape")


_O_BLOB = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)


def read_blob(p: Path) -> str | None:
    """A file-history blob: never through a symlink, only a regular file (checked on the fd)."""
    try:
        fd = os.open(p, _O_BLOB | getattr(os, "O_BINARY", 0))
    except (OSError, ValueError):
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            return dec(f.read())
    except OSError:
        return None
    finally:
        os.close(fd)


def apply_hunks(text: str, hunks: Iterable[Mapping[str, Any]]) -> str | None:
    """Apply unified hunks with strict context matching; None if they don't fit."""
    lines = text.split("\n")
    out: list[str] = []
    pos = 0
    try:
        for h in sorted(hunks, key=lambda h: int(h["oldStart"])):
            old = [x[1:] for x in h["lines"] if x[:1] in (" ", "-")]
            new = [x[1:] for x in h["lines"] if x[:1] in (" ", "+")]
            start = int(h["oldStart"]) - (1 if old else 0)
            if start < pos or lines[start : start + len(old)] != old:
                return None
            out += lines[pos:start] + new
            pos = start + len(old)
    except (KeyError, TypeError, ValueError):
        return None
    return "\n".join(out + lines[pos:])


def apply_ops(text: str, ops: list[tuple[str, str, bool]]) -> tuple[str | None, str | None]:
    """Edit/MultiEdit string replacement. Returns (new_text, failure_note)."""
    for old, new, replace_all in ops:
        if old == "":
            if text != "":
                return None, "empty old_string on a non-empty file; state unknown"
            text = new
            continue
        n = text.count(old)
        if n == 0:
            return None, "old_string not found; state unknown"
        if n > 1 and not replace_all:
            return None, "old_string not unique; state unknown"
        text = text.replace(old, new) if replace_all else text.replace(old, new, 1)
    return text, None


def ranges(lines: Mapping[int, str]) -> tuple[tuple[int, int], ...]:
    out: list[tuple[int, int]] = []
    for n in sorted(lines):
        if out and out[-1][1] == n - 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return tuple(out)


def partial_text(state: State) -> str:
    """PARTIAL content convention shared with cli.safety.render_partial: the known lines only,
    in order, each with its own line ending (the file's last line may have none)."""
    _, lines, _total, no_nl = state
    return "".join(lines[n] + ("" if n == no_nl else "\n") for n in sorted(lines))


def _fixed(pattern: str) -> str:
    """The folder part of a glob pattern before its first wildcard component."""
    parts = pattern.split("/")
    i = next((i for i, part in enumerate(parts) if _GLOB.search(part)), len(parts))
    return "/".join(parts[:i]) or "/"


def _top_folder(path: str, root: str) -> str | None:
    """root/<first folder> when path lies in a folder below root, else None (bug 1)."""
    rest = path[len(root.rstrip("/")) + 1 :] if under(path, root) else ""
    return root.rstrip("/") + "/" + rest.split("/", 1)[0] if "/" in rest else None


def state_bytes(state: State) -> bytes | None:
    if state[0] == "E":
        return enc(state[1])
    if state[0] == "P":
        return enc(partial_text(state))
    return None


def step(state: State, ev: Ev) -> tuple[State, list[Draft]]:
    """Apply one single-path event. Returns the new state and the versions it emits."""
    k, src = ev.kind, ev.source
    w = ev.warnings
    if k == "full":
        body, base = ev.data
        drafts: list[Draft] = []
        if base is not None and state != ("E", base):
            warn = (OUTSIDE,) if state[0] == "E" else ()
            drafts.append(Draft(("E", base), ev, Source.ORIGINAL_FILE, warnings=warn))
        text: str | None = read_blob(body) if isinstance(body, Path) else body
        if text is None:
            return state, drafts
        if src is Source.FILE_HISTORY and state[0] == "E" and state[1] != text:
            w = (*w, "changed outside Claude (file-history backup differs)")
        new: State = ("E", text)
        return new, [*drafts, Draft(new, ev, src, ev.note, w)]
    if k == "edit":
        base, ops, hunks, user_modified = ev.data
        drafts = []
        if base is not None and state != ("E", base):
            warn = (OUTSIDE,) if state[0] == "E" else ()
            drafts.append(Draft(("E", base), ev, Source.ORIGINAL_FILE, warnings=warn))
            state = ("E", base)
        if state[0] != "E":
            note: str | None = "edit on a file never seen in full; state unknown"
            if state[0] == "A" and ops and ops[0][0] == "":
                text, _ = apply_ops("", ops)
                if text is not None:
                    return ("E", text), [*drafts, Draft(("E", text), ev, src, ev.note, w)]
            return UNKNOWN, [*drafts, Draft(UNKNOWN, ev, src, note, w)]
        cur = state[1]
        if user_modified and hunks:
            text, note = apply_hunks(cur, hunks), "structuredPatch did not apply; state unknown"
            src = Source.STRUCTURED_PATCH
        else:
            text, note = apply_ops(cur, ops)
            if text is not None and hunks:
                check = apply_hunks(cur, hunks)
                # shortcut: a difference only in the final newline is trusted to the exact
                # string ops (jsdiff's "\ No newline" markers), revisit if verify disagrees
                if check is None or check.rstrip("\n") != text.rstrip("\n"):
                    text, note = None, "structuredPatch disagrees with the edit; state unknown"
        if text is None:
            return UNKNOWN, [*drafts, Draft(UNKNOWN, ev, src, note, w)]
        new = ("E", text)
        return new, [*drafts, Draft(new, ev, src, ev.note, w)]
    if k == "hunks":
        if state[0] == "E":
            text = apply_hunks(state[1], ev.data)
            if text is not None:
                return ("E", text), [Draft(("E", text), ev, src, ev.note, w)]
        return UNKNOWN, [Draft(UNKNOWN, ev, src, "bashEditDiff did not apply; state unknown", w)]
    if k == "range":
        start, lines, total = ev.data
        got = {start + i: line for i, line in enumerate(lines)}
        if state[0] == "E":
            have = state[1].split("\n")
            if all(n - 1 < len(have) and have[n - 1] == t for n, t in got.items()) and (
                total is None or total == len(have)
            ):
                return state, [Draft(state, ev, src, "range read agrees with known text", w)]
            w = (*w, "changed outside Claude (range read differs)")
            state = UNKNOWN
        last = start + len(lines) - 1
        no_nl = None
        if lines and (total is None or last == total):
            if lines[-1] == "" and len(lines) > 1:
                del got[last]  # the empty piece after the file's final newline
            else:
                no_nl = last
        if state[0] == "P" and state[2] == total:
            got = {**state[1], **got}
            no_nl = no_nl or state[3]
        new = ("P", got, total, no_nl)
        return new, [Draft(new, ev, src, ev.note, w)]
    if k == "set":
        new = ev.data
        return new, [Draft(new, ev, src, ev.note, w)]
    if k in ("absent", "rm"):
        return ABSENT, [Draft(ABSENT, ev, src, ev.note, w, moved_to=ev.data)]
    # "unknown", "binary"
    return UNKNOWN, [Draft(UNKNOWN, ev, src, ev.note, w)]


def _join(node: str, part: str) -> str:
    return node + part if node.endswith("/") else f"{node}/{part}"


def _looks_like_file(path: str) -> bool:
    """R7 heuristic for `mv f dst` onto an untracked dst: a dotted name is a rename target.
    shortcut: `mv f Makefile2` counts as ambiguous (dst unknown), revisit if users report it."""
    return "." in path.rsplit("/", 1)[-1].lstrip(".")


AMBIGUOUS = "moved by Bash mv; the destination may be a directory, so its new path is unknown"
UNTRACKED_SRC = "overwritten by Bash mv/cp from an untracked file; state unknown"
KEPT = "Bash mv/cp -n/-i/-u/-l may have left the existing file as it was; state unknown"
SKEW = "timestamps disagree with content (an earlier-ordered edit started from this text)"


def advance(log: PathLog, ev: Ev) -> list[Draft]:
    """One path's step plus the RT-09 skew check, shared by run() and core.content() so a
    re-materialized timeline lines up draft for draft with the scan."""
    prev = log.state
    log.state, drafts = step(prev, ev)
    if ev.kind in ("full", "edit") and ev.origin is not None:
        tp = ev.origin.transcript
        base = ev.data[1] if ev.kind == "full" else ev.data[0]
        # RT-09: our text equals what another transcript's (main thread or a subagent)
        # earlier-ordered edit started from, so this event really came first (clock skew);
        # don't call the result exact. RT-29: keyed by transcript, since subagents share
        # their parent's session id.
        if (
            ev.kind == "full"
            and log.state[0] == "E"
            and log.state != prev
            and (base is None or prev != ("E", base))
            and log.bases.get(log.state[1], {tp}) - {tp}
        ):
            log.state = UNKNOWN
            drafts[-1] = Draft(UNKNOWN, ev, drafts[-1].source, SKEW, ev.warnings)
        if isinstance(base, str):
            log.bases.setdefault(base, set()).add(tp)
    return drafts


def _seal(log: PathLog, drafts: list[Draft]) -> None:
    for d in drafts:
        kind = d.state[0]
        data = state_bytes(d.state)
        if data is not None:
            d.size, d.sha256 = len(data), hashlib.sha256(data).hexdigest()
        if kind == "P":
            d.known = ranges(d.state[1])
        if kind in ("E", "P") and d.ev.confirmed:
            old = log.held.get(kind)
            if old is not None:
                old.state = (kind,)
            log.held[kind] = d
        elif kind in ("E", "P"):
            d.state = (kind,)


def run(events: Iterable[Ev]) -> dict[str, PathLog]:
    """Global replay in merged order. Multi-path ops (rm -r, globs, mv, cp) expand here
    against the paths tracked at that moment."""
    logs: dict[str, PathLog] = {}
    # RT-08: directory key -> child keys, so a subtree or a glob only visits what it can match
    kids: dict[str, set[str]] = {}

    names: dict[str, set[str]] = {}  # last component -> keys of files and folders (bug 3)

    def index(gk: str) -> None:
        while gk != "/" and "/" in gk:
            names.setdefault(gk[gk.rindex("/") + 1 :], set()).add(gk)
            parent = gk[: gk.rindex("/")] or "/"
            have = kids.get(parent)
            if have is not None:
                have.add(gk)
                return
            kids[parent] = {gk}
            gk = parent

    def below(nodes: list[str]) -> list[str]:
        out: list[str] = []
        stack = [c for n in nodes for c in kids.get(n, ())]
        while stack:
            n = stack.pop()
            if n in logs:
                out.append(n)
            stack += kids.get(n, ())
        return out

    def subtree(pk: str, self_too: bool = True) -> list[str]:
        pk = pk.rstrip("/") or "/"
        out = sorted(below([pk]))
        return [pk, *out] if self_too and pk in logs else out

    def glob_hits(pk: str, recursive: bool) -> list[str]:
        parts = pk.split("/")
        nodes = ["/" if parts[0] == "" else parts[0]]
        for part in parts[1:]:
            if not part:
                continue
            if _GLOB.search(part):
                m = re.compile(translate(part)).match
                nodes = [c for n in nodes for c in kids.get(n, ()) if m(c[c.rindex("/") + 1 :])]
            else:
                nodes = [c for c in (_join(n, part) for n in nodes) if c in kids or c in logs]
        hits = [n for n in nodes if n in logs] + (below(nodes) if recursive else [])
        return sorted(set(hits))

    def apply(path: str, ev: Ev) -> None:
        gk = group_key(path)
        log = logs.get(gk)
        if log is None:
            if ev.soft:
                return
            log = logs[gk] = PathLog(path)
            index(gk)
        log.display = path
        log.evs.append(ev)
        drafts = advance(log, ev)
        _seal(log, drafts)
        log.drafts += drafts

    def named_hits(pk: str) -> list[str]:
        """A path a script names and all below it; a glob pattern (`src/**/*.py`) names the files
        under its fixed folder whose name matches its last part."""
        if not _GLOB.search(pk):
            return subtree(pk)
        name = re.compile(translate(pk.rsplit("/", 1)[-1])).match
        return [g for g in subtree(_fixed(pk)) if name(g[g.rindex("/") + 1 :])]

    def script_hits(ev: Ev) -> list[str]:
        """Tracked paths a script run may have changed: what its exact text (at run time) names,
        else everything under the folder it ran in (only its direct files when that folder is
        home). Never the script itself."""
        script, shallow = ev.data
        sk = group_key(script) if script else None
        slog = logs.get(sk) if sk else None
        text = slog.state[1] if slog is not None and slog.state[0] == "E" else None
        named = script_paths(text, ev.path or "") if text is not None else None
        pk = group_key(ev.path or "")
        covers = [_fixed(group_key(p)) for p in named or () if _GLOB.search(p)]
        if shallow and any(f == pk or under(pk, f) for f in covers):
            named = None  # from home, a pattern over all of home narrows nothing: home rule
        if named is None:
            if not shallow:
                hits = subtree(pk)
            else:  # run from home: its direct files, and the top folder the script lives in
                hits = sorted(c for c in kids.get(pk, ()) if c in logs)
                top = _top_folder(group_key(script), pk) if script else None
                if top:
                    hits = sorted({*hits, *subtree(top)})
        else:
            hits = sorted({g for p in named for g in named_hits(group_key(p))})
        return [g for g in hits if g != sk]

    def derived(ev: Ev, kind: str, path: str, data: Any = None, note: str | None = None) -> Ev:
        return Ev(
            kind,
            path,
            ev.source,
            data,
            ev.ts,
            ev.origin,
            ev.confirmed,
            False,
            ev.command,
            note or ev.note,
            ev.warnings,
            ev.ots,
        )

    for ev in events:
        k = ev.kind
        if k in ("rm_tree", "rmglob", "unknown_tree", "unknown_glob"):
            recursive = True if k == "unknown_tree" else ev.data
            pk = group_key(ev.path or "")
            if k.endswith("_tree"):
                hits = subtree(pk) if recursive else [pk] if pk in logs else []
            else:
                hits = glob_hits(pk, recursive)
            kind = "rm" if k.startswith("rm") else "unknown"
            for g in hits:
                apply(logs[g].display, derived(ev, kind, logs[g].display))
        elif k in ("mv", "cp"):
            srcs, dst, into, keep = ev.data
            dk = group_key(dst)
            if into is None and subtree(dk, False):
                into = True
            for s in srcs:
                sk, s = group_key(s), s.rstrip("/")
                base = dst.rstrip("/") + ("/" + s.rsplit("/", 1)[-1] if into else "")
                bk = group_key(base)
                moves = subtree(sk)
                if not moves:  # RT-01: untracked source, so the target's content is unknown
                    for g in subtree(bk):
                        disp = logs[g].display
                        apply(disp, derived(ev, "unknown", disp, note=UNTRACKED_SRC))
                    continue
                # R7/RT-04: a tracked file moved onto an untracked, undotted name may have gone
                # into a directory; never fabricate a file there.
                ambiguous = into is None and bk not in logs and not _looks_like_file(base)
                for g in moves:
                    disp = logs[g].display
                    target = base + disp[len(s) :]
                    st = logs[g].state
                    if g == sk and ambiguous:
                        if k == "mv":
                            apply(disp, derived(ev, "rm", disp, None, AMBIGUOUS))
                        continue
                    # a never-seen target may be an untouched existing file: unknown, not a copy
                    tlog = logs.get(group_key(target))
                    if keep and (tlog is None or tlog.state != ABSENT):
                        apply(target, derived(ev, "unknown", target, note=KEPT))
                        continue
                    if k == "mv":
                        apply(disp, derived(ev, "rm", disp, target))
                    apply(target, derived(ev, "set", target, st))
        elif k == "unknown_anywhere":  # bug 3: a relative name after a cd we couldn't follow
            suffix, tree = ev.data
            tail = group_key("/" + suffix)
            nodes = sorted(
                n for n in names.get(tail[tail.rindex("/") + 1 :], ()) if n.endswith(tail)
            )
            for g in sorted({n for n in nodes if n in logs} | set(below(nodes) if tree else ())):
                apply(logs[g].display, derived(ev, "unknown", logs[g].display))
        elif k == "script":
            for g in script_hits(ev):
                apply(logs[g].display, derived(ev, "unknown", logs[g].display))
        elif ev.path is not None:
            apply(ev.path, ev)
    return logs
