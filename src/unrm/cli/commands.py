"""Typer commands. Engine access goes through unrm.engine.api only (attribute lookups, so
tests can monkeypatch it); every write goes through unrm.cli.safety."""

from __future__ import annotations

import fnmatch
import importlib.metadata
import io
import itertools
import json
import os
import posixpath
import re
import shlex
import sys
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from typer.core import TyperCommand, TyperGroup

from unrm.cli import safety
from unrm.cli.text import (
    best_label,
    clean,
    clean_text,
    cmd_view,
    disk_label,
    display_root,
    local_ts,
    stale_note,
    tz_label,
    warning_notes,
    what,
)
from unrm.engine import api
from unrm.engine.api import DiskStatus, FileRecord, Filter, Index, Quality, Version
from unrm.engine.paths import canon, group_key, is_windows, under

OK, NOTHING, USAGE, REFUSED, PARTIAL_ONLY = 0, 1, 2, 3, 4

EPILOG = """\
Run bare `unrm` in a terminal to open the interactive browser (TUI).

Times (T): ISO-8601 (2026-12-01T14:03:22, trailing Z = UTC), YYYY-MM-DD (local \
midnight) or relative 30m / 3h / 2d / 1w. Naive times are local.

Exit codes: 0 ok; 1 nothing matched or nothing written; 2 usage error; \
3 refused for safety (unsafe path, claude dir, --force without a terminal, write \
error); 4 only partial rebuilds written.

Claude Code deletes old sessions; default 30 days (cleanupPeriodDays in \
settings.json). Files only touched in deleted sessions can't be recovered. \
See `unrm doctor`."""

RESTORE_EPILOG = """\
Without --to, files go to a new ./unrm-restored/<time>/ folder that mirrors each \
file's full original path (e.g. unrm-restored/<time>/home/me/proj/a.py).

--project filters the files to that folder; with --in-place it is also the only \
folder written to. --in-place creates missing files only. --force allows \
overwriting existing files (in place too): it asks y/N per file in a terminal (a = yes to \
the rest) and keeps a <name>.unrm-bak-<time> copy first. Partial rebuilds are skipped unless \
--yes-partial; they are written as <name>.unrm-partial and never in place."""


class _JsonErrors(TyperGroup):
    """With --json anywhere on the command line (before `--`), usage errors go to stdout as JSON.

    This includes unknown commands and errors raised before any command runs."""

    def make_context(
        self, info_name: str | None, args: list[str], parent: Any = None, **extra: Any
    ) -> Any:
        # shortcut: a --json token used as an option value (e.g. --glob --json) also counts,
        # parse argv properly if that ever matters
        want = "--json" in (args[: args.index("--")] if "--" in args else args)
        try:
            ctx = super().make_context(info_name, args, parent, **extra)
        except typer.TyperException as e:
            if want:
                _usage_json(e)
            raise
        ctx.meta["unrm.json"] = want
        return ctx

    def invoke(self, ctx: Any) -> Any:
        try:
            return super().invoke(ctx)
        except typer.TyperException as e:  # Click's UsageError / BadParameter derive from it
            if ctx.meta.get("unrm.json"):
                _usage_json(e)
            raise


class _PathCommand(TyperCommand):
    """Typer braces required arguments, so PATH arguments are optional, checked in the command."""

    def collect_usage_pieces(self, ctx: Any) -> list[str]:
        return [x.replace("[PATH]", "PATH") for x in super().collect_usage_pieces(ctx)]


app = typer.Typer(
    cls=_JsonErrors,
    add_completion=False,
    no_args_is_help=False,
    help="Get back files Claude Code wrote, edited or read, from its local logs.",
    epilog=EPILOG,
)


@dataclass
class Ctx:
    claude_dir: Path
    json: bool
    verbose: int
    out: Console
    err: Console


# --- helpers -----------------------------------------------------------------

_REL = re.compile(r"^(\d+)\s*([smhdw])$")
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def parse_time(value: str | None, now: datetime | None = None) -> datetime | None:
    """ISO-8601, YYYY-MM-DD (local midnight) or relative 3h/2d -> aware UTC datetime."""
    if value is None:
        return None
    s = value.strip()
    try:
        m = _REL.match(s)
        if m:
            now = now or datetime.now(timezone.utc)
            dt = now - timedelta(**{_UNITS[m.group(2)]: int(m.group(1))})
        else:
            dt = datetime.fromisoformat(s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s)
            if dt.tzinfo is None:
                dt = dt.astimezone()  # naive = local time
            dt = dt.astimezone(timezone.utc)
    except (OverflowError, OSError):  # Windows: OSError from astimezone() outside 1970..3000
        raise typer.BadParameter(f"time out of range: {value!r}") from None
    except ValueError as e:
        if "range" in str(e) or "must be in" in str(e):
            raise typer.BadParameter(f"time out of range: {value!r}") from None
        msg = f"can't read time {value!r}: use ISO-8601, YYYY-MM-DD or 3h/2d"
        raise typer.BadParameter(msg) from None
    if not 2 <= dt.year <= 9998:  # margin so later +/- a day can't overflow
        raise typer.BadParameter(f"time out of range: {value!r}")
    return dt


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


_short = local_ts


def _session(v: Version | None) -> str | None:
    return v.origin.session_id if v and v.origin else None


def _get(ctx: typer.Context, as_json: bool = False) -> Ctx:
    obj = ctx.find_object(Ctx)
    assert obj is not None
    obj.json = obj.json or as_json  # the command's own --json also sends errors to stdout
    return obj


# C1, bidi, zero-width and other format chars are legal raw in JSON strings; \u-escape them
# (as UTF-16 pairs above U+FFFF) so `cat` is safe too
_JSON_UNSAFE = re.compile("[^\x00-\x7e]")


def _json_esc(m: re.Match[str]) -> str:
    ch = m.group()
    if unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Zl", "Zp"):
        return ch
    b = ch.encode("utf-16-be", "surrogatepass")
    return "".join(f"\\u{b[i]:02x}{b[i + 1]:02x}" for i in range(0, len(b), 2))


def _emit_json(c: Ctx | None, data: Any) -> None:
    out = c.out.file if c else sys.stdout
    text = _JSON_UNSAFE.sub(_json_esc, json.dumps(data, indent=2, ensure_ascii=False))
    try:
        text.encode(getattr(out, "encoding", None) or "utf-8")
    except UnicodeEncodeError:
        # backslashreplace output (\U0001f98a, \xe9) is not valid JSON; json's own \u escapes are.
        text = _JSON_UNSAFE.sub(_json_esc, json.dumps(data, indent=2))
    out.write(text + "\n")


def _e(s: object) -> str:
    """Untrusted string -> safe Rich markup."""
    return escape(clean(str(s)))


def _usage_json(e: typer.TyperException) -> NoReturn:
    """Usage error as one JSON object on stdout (via _emit_json, which escapes hostile chars)."""
    _emit_json(None, {"error": e.format_message(), "code": e.exit_code})
    raise typer.Exit(e.exit_code) from None


def _fail(c: Ctx, code: int, msg: str, details: list[str] | None = None) -> NoReturn:
    """Fatal error: text on stderr, or with JSON output on, one JSON object on stdout."""
    if c.json:
        _emit_json(c, {"error": msg, "code": code, **({"details": details} if details else {})})
    else:
        c.err.print(f"unrm: {_e(msg)}")
        for d in details or []:
            c.err.print(f"  {_e(d)}")
    raise typer.Exit(code)


def _scan(c: Ctx, flt: Filter | None = None) -> Index:
    if not c.claude_dir.is_dir():
        _fail(
            c,
            USAGE,
            f"claude dir not found: {c.claude_dir} "
            "(set --claude-dir, UNRM_CLAUDE_DIR or CLAUDE_CONFIG_DIR)",
        )
    index = api.scan(c.claude_dir, flt)
    if c.verbose:
        s = index.stats
        c.err.print(
            f"scanned {s.transcripts} transcripts, {s.lines} lines in {s.seconds:.2f}s; "
            f"garbled {s.garbled}, duplicates {s.duplicates}"
        )
        for name, counter in (("skipped", s.skipped), ("unknown shapes", s.unknown_shapes)):
            if counter:
                pairs = ", ".join(f"{k}={n}" for k, n in counter.most_common())
                c.err.print(f"{name}: {_e(pairs)}")
    return index


def _has_glob(p: str) -> bool:
    return any(ch in p for ch in "*?[")


def _is_abs(p: str) -> bool:
    return p.startswith("/") or bool(re.match(r"^[A-Za-z]:", p))


# each separate "**/" doubles the fnmatch patterns tried; 2**6 = 64 per path is the bound
_MAX_GLOBSTARS = 6


def _glob(path: str, pattern: str) -> bool:
    """fnmatchcase ("*" also crosses "/"), where each "**/" may also match zero folders."""
    # shortcut: tries 2**n patterns for n separate "**/", so n is capped at _MAX_GLOBSTARS;
    # an exact DP matcher would lift the cap (one (?:.*/)? regex backtracks worse, measured)
    parts = re.sub(r"(?:\*\*/)+", "**/", pattern).split("**/")  # "**/**/" means "**/"
    if len(parts) - 1 > _MAX_GLOBSTARS:
        raise typer.BadParameter(f"a glob may have at most {_MAX_GLOBSTARS} separate **/ parts")
    return any(
        fnmatch.fnmatchcase(path, "".join(p + s for p, s in zip(parts, (*seps, ""), strict=True)))
        for seps in itertools.product(("*/", ""), repeat=len(parts) - 1)
    )


def _keys(arg: str) -> list[str]:
    """Log keys a user path may mean, canonical like log keys (canon): each of
    safety.user_paths(arg), and the arg as typed (a POSIX-style "/x" log key on Windows)."""
    forms = [*safety.user_paths(arg), arg.replace(os.sep, "/")]
    return list(dict.fromkeys(k for k in map(canon, forms) if k))


def _within(path: str, keys: list[str]) -> bool:
    """path is one of keys or inside one, compared as group_key like the engine."""
    g = group_key(path)
    return any(g == k or under(g, k) for k in map(group_key, keys))


def _spellings(rec: FileRecord) -> int:
    """How many log keys paths.group_key merged into rec (RT-15)."""
    if is_windows(rec.path):  # Windows paths fold everywhere; drive-letter case varies
        return 1
    # core._record keeps the record's events on _unrm_evs; each has its own canonical log key
    return len({e.path for e in getattr(rec, "_unrm_evs", ()) if e.path})


def _matcher(arg: str) -> Callable[[str], bool]:
    """restore/show args: an exact path or a folder (any _keys form); a glob anchored at each
    _keys form; or a glob with no "/", matched against the basename."""
    if _has_glob(arg) and "/" not in arg.replace(os.sep, "/"):
        return lambda path: fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], arg)
    keys = _keys(arg)
    if _has_glob(arg):
        return lambda path: any(_glob(path, k) for k in keys)
    return lambda path: _within(path, keys)


def _suffix_root(path: str, arg: str) -> str | None:
    """The shallowest file or folder in path whose last components are arg, else None.
    Whole components only: "src" never matches "mysrc"."""
    s = "/" + posixpath.normpath(arg.replace(os.sep, "/")).strip("/")
    i = path.find(s + "/")
    return path[: i + len(s)] if i >= 0 else (path if path.endswith(s) else None)


def _real_matches(files: list[FileRecord], arg: str) -> list[FileRecord]:
    """Records whose key, cut at the shallowest component named like the arg's last one, has the
    arg's realpath: files logged through a symlinked folder, found by their real path."""
    try:
        want = group_key(os.path.realpath(arg))
    except (OSError, ValueError):
        return []
    name = posixpath.normpath(arg.replace(os.sep, "/")).rsplit("/", 1)[-1]
    seen: dict[str, bool] = {}
    out = []
    # shortcut: only keys with a component named like the arg's last one (same case) are
    # resolved; widen if a renamed symlinked file or a differently cased path must match
    for r in files:
        root = _suffix_root(r.path, name)
        if root is None or not os.path.isabs(root):
            continue
        if root not in seen:
            try:  # non-strict: a deleted file in a symlinked folder that still exists resolves
                seen[root] = group_key(os.path.realpath(root)) == want
            except (OSError, ValueError):
                seen[root] = False
        if seen[root]:
            out.append(r)
    return out


def _glob_matcher(pattern: str) -> Callable[[str], bool]:
    """--glob: absolute or ./-relative patterns as _matcher; others match at any depth (a name
    with no wildcard is a file or folder of that name; no "/" means the basename)."""
    p = pattern.replace(os.sep, "/")
    anchored = _is_abs(p) or p in (".", "..") or p.startswith(("./", "../"))
    if anchored or ("/" not in p and _has_glob(p)):
        return _matcher(pattern)
    if not _has_glob(p):
        return lambda path: _suffix_root(path, p) is not None
    return lambda path: _glob(path, "*/" + p.rstrip("/"))


def _in_project(files: list[FileRecord], project: Path | None) -> list[FileRecord]:
    """Records at or under --project (any _keys form, compared like the engine)."""
    if project is None:
        return files
    keys = _keys(os.path.expanduser(project.as_posix()))
    return [r for r in files if _within(r.path, keys)]


_best_label = best_label


def _removed_text(rec: FileRecord, full: bool, dest: bool = True) -> str | None:
    v = rec.removed_by
    if not v:
        return None
    sess = (_session(v) or "?")[:8]
    to = f" → {rec.moved_to}" if dest and rec.moved_to else ""
    return f"removed by {what(v, full)}{to} in session {sess} at {_short(v.ts)}"


def _file_json(rec: FileRecord) -> dict[str, Any]:
    rb, sb = rec.removed_by, rec.stale_by
    return {
        "path": rec.path,
        "disk": rec.disk.value,
        "best": rec.best.quality.value if rec.best else None,
        "best_source": rec.best.source.value if rec.best else None,
        "stale": rec.stale_by is not None,
        "stale_by": None
        if sb is None
        else {"source": sb.source.value, "ts": _iso(sb.ts), "command": sb.command},
        "last_touched": _iso(rec.last_touched),
        "sessions": rec.sessions,
        "versions": len(rec.versions),
        "binary": rec.binary,
        "removed_by": None
        if rb is None
        else {"command": rb.command, "session": _session(rb), "ts": _iso(rb.ts)},
        "moved_to": rec.moved_to,
    }


def _select(index: Index, missing: bool, glob: str | None) -> list[FileRecord]:
    recs = [r for r in index.files.values() if not missing or r.disk == DiskStatus.MISSING]
    if glob:
        m = _glob_matcher(glob)
        recs = [r for r in recs if m(r.path)]
    return sorted(recs, key=lambda r: r.path)


def _print_files(
    c: Ctx, recs: list[FileRecord], removed: bool, not_rebuildable: int = 0, hidden: bool = False
) -> None:
    note = (
        f"{not_rebuildable} not rebuildable "
        + ("(hidden by --restorable)" if hidden else "(--restorable hides them)")
        if not_rebuildable
        else None
    )
    if not recs:
        c.err.print("no files match")
        if note:
            c.err.print(note)
        return
    t = Table(box=None, header_style="bold")
    t.add_column("path", overflow="fold")
    t.add_column("status")
    t.add_column("best")
    t.add_column("last touched", no_wrap=True)
    t.add_column("session")
    if removed:
        t.add_column("removed", overflow="fold")
    for r in recs:
        row = [
            _e(r.path),
            disk_label(r),
            _best_label(r) or "—",
            _short(r.last_touched),
            _e((r.sessions[-1] if r.sessions else "—")[:8]),
        ]
        if removed:
            row.append(_e(_removed_text(r, c.verbose > 0) or ""))
        t.add_row(*row)
    c.out.print(t)
    c.err.print(f"{len(recs)} file(s); {tz_label()}")
    if note:
        c.err.print(note)


JsonOpt = Annotated[bool, typer.Option("--json", metavar="", help="Machine-readable output.")]
ProjectOpt = Annotated[Path | None, typer.Option("--project", help="Only files under this folder.")]
SinceOpt = Annotated[
    str | None, typer.Option("--since", metavar="T", help="Touched at/after T (see below).")
]
BeforeOpt = Annotated[
    str | None, typer.Option("--before", metavar="T", help="View logs as of T (see below).")
]
GlobOpt = Annotated[
    str | None, typer.Option("--glob", help="Name, path or glob; relative ones match at any depth.")
]
RestorableOpt = Annotated[
    bool,
    typer.Option("--restorable", metavar="", help="Hide files with nothing to rebuild (best —)."),
]


def _flag(name: str, help: str) -> Any:
    return typer.Option(name, metavar="", help=help)


def _list(
    ctx: typer.Context,
    missing: bool,
    glob: str | None,
    project: Path | None,
    since: str | None,
    before: str | None,
    as_json: bool,
    removed: bool,
    restorable: bool = False,
) -> None:
    c = _get(ctx, as_json)
    # --project is matched here, not in the engine, so every _keys form of it counts
    flt = Filter(since=parse_time(since), before=parse_time(before))
    recs = _in_project(_select(_scan(c, flt), missing, glob), project)
    nb = sum(1 for r in recs if r.best is None)
    if restorable:
        recs = [r for r in recs if r.best is not None]
    if c.json or as_json:
        _emit_json(c, {"files": [_file_json(r) for r in recs]})
    else:
        _print_files(c, recs, removed, nb, restorable)
    if not recs:
        raise typer.Exit(NOTHING)


# --- commands ----------------------------------------------------------------


@app.command("list", epilog=EPILOG)
def list_cmd(
    ctx: typer.Context,
    missing: Annotated[bool, _flag("--missing", "Only files not on disk.")] = False,
    glob: GlobOpt = None,
    project: ProjectOpt = None,
    since: SinceOpt = None,
    before: BeforeOpt = None,
    restorable: RestorableOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Every file found in the logs."""
    _list(ctx, missing, glob, project, since, before, as_json, removed=False, restorable=restorable)


@app.command("missing", epilog=EPILOG)
def missing_cmd(
    ctx: typer.Context,
    glob: GlobOpt = None,
    project: ProjectOpt = None,
    since: SinceOpt = None,
    before: BeforeOpt = None,
    restorable: RestorableOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Files no longer on disk, with what removed them when logged. Alias: deleted."""
    _list(ctx, True, glob, project, since, before, as_json, removed=True, restorable=restorable)


app.command("deleted", help="Alias for missing.", epilog=EPILOG)(missing_cmd)


def _lookup(index: Index, arg: str, project: Path | None = None) -> tuple[list[FileRecord], bool]:
    """(records, ambiguous): direct matches, else (non-glob only) files whose key has arg's
    realpath (logged through a symlinked folder), else files whose path ends with arg or that
    sit in a folder that does; ambiguous if those are 2+ different files or folders.
    --project filters first, so a suffix unique under it isn't called ambiguous."""
    files = _in_project(list(index.files.values()), project)
    m = _matcher(arg)
    recs = [r for r in files if m(r.path)]
    if recs or _has_glob(arg):
        return recs, False
    recs = _real_matches(files, arg)
    if recs:
        return recs, False
    roots = {r.path: _suffix_root(r.path, arg) for r in files}
    recs = [r for r in files if roots[r.path]]
    return recs, len({roots[r.path] for r in recs}) > 1


def _no_match(arg: str) -> str:
    # a list --glob that searches wider: relative globs and bare names match at any depth there
    p = posixpath.normpath(arg.replace(os.sep, "/"))
    name = p.rsplit("/", 1)[-1]
    if _has_glob(p) and not _is_abs(p):
        q = p
    elif "/" in p:
        q = name
    else:
        q = "*" + name
    hint = shlex.quote(q)
    return f"no file in the logs matches {arg}; try: unrm list --glob {hint}"


def _ambiguous(c: Ctx, arg: str, recs: list[FileRecord]) -> NoReturn:
    paths = sorted(r.path for r in recs)[:20]
    _fail(c, NOTHING, f"{len(recs)} files match {arg}; be more specific:", paths)


def _find_one(c: Ctx, index: Index, path: str, project: Path | None = None) -> FileRecord:
    recs, _ = _lookup(index, path, project)
    exact = [r for r in recs if r.path in (path, *_keys(path))]
    if len(exact) == 1 or len(recs) == 1:
        return (exact or recs)[0]
    if not recs:
        _fail(c, NOTHING, _no_match(path))
    _ambiguous(c, path, recs)


@app.command("show", cls=_PathCommand, epilog=EPILOG)
def show_cmd(
    ctx: typer.Context,
    path: Annotated[
        str | None, typer.Argument(metavar="PATH", help="File path (or unique suffix).")
    ] = None,
    at: Annotated[
        str | None, typer.Option("--at", metavar="T", help="Only versions at/before T.")
    ] = None,
    diff: Annotated[
        bool, typer.Option("--diff/--no-diff", metavar="", help="Diffs between versions.")
    ] = True,
    project: ProjectOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Timeline of one file."""
    c = _get(ctx, as_json)
    if path is None:
        _fail(
            c, USAGE, "show needs a PATH (a file path or unique suffix), e.g. unrm show src/app.py"
        )
    at_dt = parse_time(at)
    rec = _find_one(c, _scan(c), path, project)
    versions = [v for v in rec.versions if at_dt is None or (v.ts is not None and v.ts <= at_dt)]
    chosen = api.version_at(rec, at_dt)
    rows: list[dict[str, Any]] = []
    prev: Version | None = None
    for v in versions:
        d = None
        if diff and v.quality == Quality.EXACT:
            d = api.unified_diff(prev, v) if prev is not None else None
            prev = v
        rows.append(
            {
                "ts": _iso(v.ts),
                "source": v.source.value,
                "quality": v.quality.value,
                "session": _session(v),
                "confirmed": v.confirmed,
                "size": v.size,
                "sha256": v.sha256,
                "command": v.command,
                "note": v.note,
                "warnings": list(v.warnings),
                "diff": d,
            }
        )
    if c.json or as_json:
        data = _file_json(rec)
        data["restore_version"] = versions.index(chosen) if chosen in versions else None
        data["timeline"] = rows
        _emit_json(c, data)
        return
    c.out.print(f"[bold]{_e(rec.path)}[/]  {disk_label(rec)}  best: {_best_label(rec) or '—'}")
    full = c.verbose > 0
    if rec.removed_by:
        c.out.print(_e(_removed_text(rec, full, dest=False) or ""))
        if rec.moved_to:
            c.out.print(f"moved to {_e(rec.moved_to)}")
    if rec.stale_by:
        stale = _e(stale_note(rec, full) or "")
        c.out.print(f"[yellow]stale:[/] best is {stale}; later bytes unknown")
    for w in warning_notes(chosen) if chosen else []:
        c.out.print(f"[yellow]{_e(w)}[/] (version `unrm restore` would use)")
    c.out.print(tz_label(), style="dim")
    t = Table(box=None, header_style="bold")
    for col in ("time", "source", "quality", "session", "note"):
        t.add_column(col, overflow="fold")
    for v, row in zip(versions, rows, strict=True):
        cmd = v.command and cmd_view(v.command, full)
        note = "; ".join(x for x in (v.note or cmd, *warning_notes(v)) if x)
        if not v.confirmed:
            note = ("unconfirmed; " + note).strip("; ")
        if v is rec.stale_by:
            note = ("best is stale from here; " + note).strip("; ")
        mark = (" (!)" if v.warnings else "") + (" *" if v is chosen else "")
        t.add_row(
            _short(v.ts), v.source.value, v.quality.value + mark, _e((row["session"] or "—")[:8]),
            _e(note),
        )  # fmt: skip
    c.out.print(t)
    if chosen is not None:
        c.out.print("* = version `unrm restore` would use")
    if diff:
        for v, row in zip(versions, rows, strict=True):
            if row["diff"]:
                c.out.print(f"\n[bold]{_short(v.ts)} {v.source.value}[/]")
                c.out.print(escape(clean_text(row["diff"])), highlight=False)


def _plan_json(plan: safety.RestorePlan, items: list[safety.PlannedWrite], dry: bool) -> Any:
    return {
        "root": str(plan.root),
        "in_place": plan.in_place,
        "dry_run": dry,
        "items": [
            {
                "path": i.version.path,
                "target": str(i.target),
                "action": i.action.value,
                "partial": i.partial,
                "quality": i.version.quality.value,
                "source": i.version.source.value,
                "ts": _iso(i.version.ts),
                "reason": i.reason,
                "error": i.error,
            }
            for i in items
        ],
    }


def _print_plan(
    c: Ctx, plan: safety.RestorePlan, items: list[safety.PlannedWrite], dry: bool
) -> None:
    root = display_root(plan.root)
    if dry:
        tail = "" if os.path.isdir(plan.root) else "; this folder will not be created"
        c.out.print(f"[bold]DRY RUN — nothing written{tail}[/]")
        c.out.print(f"would write to: {_e(root)}")
    else:
        c.out.print(f"output folder: {_e(root)}")
    t = Table(box=None, header_style="bold")
    for col in ("path", "action", "target", "note"):
        t.add_column(col, overflow="fold")
    for i in items:
        note = "; ".join(x for x in (i.error and f"error: {i.error}", i.reason) if x)
        writes = i.action in safety.WRITES
        target = display_root(i.target) if writes else ""
        action = f"would {i.action.value}" if dry and writes else i.action.value
        t.add_row(_e(i.version.path), action, _e(target), _e(note))
    c.out.print(t)
    if not dry:
        n = sum(1 for i in items if i.action in safety.WRITES and not i.error)
        failed = sum(1 for i in items if i.error)
        reasons = {i.reason for i in items}
        if n:
            msg = f"wrote {n} file(s) to {_e(root)}; skipped {len(items) - n - failed}"
        elif len(reasons) == 1 and None not in reasons:  # one shared cause says more than counts
            msg = f"nothing written ({_e(next(iter(reasons)))})"
        else:
            msg = f"nothing written; skipped {len(items) - failed}"
        c.out.print(msg + (f"; failed {failed}" if failed else ""))


def _stdin_is_tty() -> bool:
    return sys.stdin.isatty()


def _stdout_is_tty() -> bool:
    return sys.stdout.isatty()


def _in_git_tree(path: Path) -> bool:
    """A .git folder or file (worktree, submodule) at or above path."""
    return any(os.path.exists(p / ".git") for p in (path, *path.parents))


def _restore_select(
    c: Ctx, index: Index, paths: list[str], project: Path | None
) -> list[FileRecord]:
    found: dict[str, FileRecord] = {}
    unmatched: list[str] = []
    for p in paths:
        recs, ambiguous = _lookup(index, p, project)
        if ambiguous:
            _ambiguous(c, p, recs)
        if not recs and (project is None or not _lookup(index, p)[0]):
            unmatched.append(_no_match(p))
        found.update((r.path, r) for r in recs)
    if not found:
        if project is not None:
            unmatched.append(f"nothing matches under --project {project}")
        _fail(c, NOTHING, unmatched[0], unmatched[1:])
    for msg in unmatched:  # not fatal, and on stderr because stdout carries the plan
        c.err.print(f"unrm: {_e(msg)}")
    return sorted(found.values(), key=lambda r: r.path)


def _at_notes(r: FileRecord, v: Version, at: datetime, full: bool) -> list[str]:
    """Why the state picked for --at may not be the file's state at T."""
    vts = v.ts
    if vts is None:
        return []
    later = [x for x in r.versions if x.ts and vts < x.ts <= at]
    out = []
    unk = next((x for x in later if x.quality == Quality.UNKNOWN or x is r.stale_by), None)
    if unk is not None:
        out.append(f"stale at T: {what(unk, full)} at {_short(unk.ts)}")
    if later and later[-1].quality == Quality.ABSENT:
        out.append("file did not exist at T; restoring last content before it")
    return out


def _no_version_item(r: FileRecord, at: datetime, root: Path) -> safety.PlannedWrite:
    first = next((v.ts for v in r.versions if v.ts), None)
    reason = f"no version at or before {_short(at)} (first seen {_short(first)})"
    return safety.PlannedWrite(r.versions[0], root, safety.Action.SKIP_NO_CONTENT, False, reason)


@app.command("restore", cls=_PathCommand, epilog=RESTORE_EPILOG + "\n\n" + EPILOG)
def restore_cmd(
    ctx: typer.Context,
    paths: Annotated[
        list[str] | None,
        typer.Argument(metavar="PATH", help="Paths, folders, globs, or a unique path suffix."),
    ] = None,
    at: Annotated[
        str | None, typer.Option("--at", metavar="T", help="Restore the state at T.")
    ] = None,
    to: Annotated[Path | None, typer.Option("--to", help="Output folder.")] = None,
    in_place: Annotated[
        bool, _flag("--in-place", "Recreate missing files at their original paths.")
    ] = False,
    project: Annotated[
        Path | None,
        typer.Option("--project", help="Only files under this folder; required with --in-place."),
    ] = None,
    dry_run: Annotated[bool, _flag("--dry-run", "Show the plan only; write nothing.")] = False,
    force: Annotated[
        bool, _flag("--force", "Allow overwriting existing files (asks per file, keeps a backup).")
    ] = False,
    yes_partial: Annotated[
        bool, _flag("--yes-partial", "Also write partial rebuilds (as <name>.unrm-partial).")
    ] = False,
    as_json: JsonOpt = False,
) -> None:
    """Rebuild files into a fresh ./unrm-restored/<time>/ folder (or --to / --in-place)."""
    c = _get(ctx, as_json)
    if not paths:  # optional only so the error below can say what to type
        _fail(
            c, USAGE, "restore needs a PATH (a file, folder or glob), e.g. unrm restore src/app.py"
        )
    full = c.verbose > 0 or c.json  # JSON reasons keep whole commands, as list/show --json do
    # The shell leaves ~ unexpanded after `=`; expand only the user's own options, never log paths.
    project = project.expanduser() if project else None
    to = to.expanduser() if to else None
    if in_place and project is None:
        _fail(c, USAGE, "--in-place needs --project <folder>, e.g. --project .")
    if in_place and to is not None:
        raise typer.BadParameter("--in-place and --to can't be combined", param_hint="--to")
    if force and not dry_run and not _stdin_is_tty():
        _fail(c, REFUSED, "--force needs an interactive terminal to confirm each overwrite")
    at_dt = parse_time(at)
    recs = _restore_select(c, _scan(c), paths, project)
    versions: list[Version] = []
    notes: dict[str, list[str]] = {}
    no_version: list[FileRecord] = []
    for r in recs:
        v = api.version_at(r, at_dt)
        if v is None:  # keep it in the plan so the user sees why, but never a later version
            before = [x for x in r.versions if at_dt is None or (x.ts and x.ts <= at_dt)]
            if not before:
                if at_dt is not None and r.versions:
                    no_version.append(r)
                continue
            v = before[-1]
        elif at_dt is not None:
            notes[r.path] = _at_notes(r, v, at_dt, full)
        elif v is r.best and r.stale_by:
            notes[r.path] = [stale_note(r, full) or ""]
        notes.setdefault(r.path, []).extend(warning_notes(v))
        if (k := _spellings(r)) > 1:
            notes[r.path].append(
                f"merged from {k} log spellings that differ only by case/Unicode form "
                "(separate files if the logs come from Linux)"
            )
        versions.append(safety.with_content(r, v))
    try:
        plan = safety.plan_restore(
            versions,
            claude_dir=c.claude_dir,
            to=to,
            in_place=in_place,
            project=project,
            force=force,
        )
    except FileExistsError as e:
        _fail(c, REFUSED, str(e))
    if at_dt is not None and no_version:
        plan.items += [_no_version_item(r, at_dt, plan.root) for r in no_version]
        plan.items.sort(key=lambda i: i.version.path)
    if not yes_partial:
        plan.items = safety.skip_partials(plan.items)
    plan.items = [
        replace(i, reason="; ".join(x for x in (i.reason, *notes[i.version.path]) if x))
        if notes.get(i.version.path) and i.action in safety.WRITES
        else i
        for i in plan.items
    ]
    items = plan.items
    if not dry_run:
        items = safety.apply_plan(plan, confirm=_make_confirm(c))
    if c.json or as_json:
        _emit_json(c, _plan_json(plan, items, dry_run))
    else:
        _print_plan(c, plan, items, dry_run)
    if not dry_run and plan.fresh and os.path.isdir(plan.root) and _in_git_tree(plan.root.parent):
        c.err.print(
            "unrm: output is inside a git repo; add unrm-restored/ to .gitignore or use --to"
        )
    raise typer.Exit(_restore_code(items))


def _restore_code(items: list[safety.PlannedWrite]) -> int:
    done = [i for i in items if i.action in safety.WRITES and not i.error]
    refused = {safety.Action.SKIP_UNSAFE, safety.Action.SKIP_CLAUDE_DIR}
    if any(i.error for i in items) or (not done and any(i.action in refused for i in items)):
        return REFUSED
    if not done:
        return NOTHING
    if all(i.partial for i in done):
        return PARTIAL_ONLY
    return OK


def _make_confirm(c: Ctx) -> Any:
    state = {"all": False}

    def confirm(item: safety.PlannedWrite) -> bool:
        if state["all"]:
            return True
        if not _stdin_is_tty():
            return False
        ans = typer.prompt(
            f"overwrite {clean(str(item.target))}? (a .unrm-bak copy is kept) [y/N/a]",
            default="n",
            show_default=False,
            err=True,
        )
        ans = ans.strip().lower()
        if ans in ("a", "all"):
            state["all"] = True
        return ans in ("y", "yes", "a", "all")

    return confirm


@app.command("verify")
def verify_cmd(ctx: typer.Context, as_json: JsonOpt = False) -> None:
    """Compare rebuilt bytes against files still on disk."""
    c = _get(ctx, as_json)
    index = _scan(c)
    rep = api.verify(index)
    if c.json or as_json:
        _emit_json(
            c,
            {
                "checked": rep.checked,
                "exact": rep.exact,
                "percent": round(rep.percent, 2),
                "stale_match": rep.stale_match,
                "skipped": dict(rep.skipped),
                "by_source": {k: {"exact": e, "checked": n} for k, (e, n) in rep.by_source.items()},
                "mismatches": [
                    {"path": i.path, "reason": i.reason} for i in rep.items if not i.match
                ],
            },
        )
        return
    if rep.checked == 0:
        n = sum(1 for r in index.files.values() if r.disk != DiskStatus.MATCH)
        c.out.print(f"nothing to verify ({n} files missing/changed)")
    else:
        c.out.print(f"exact match: {rep.exact}/{rep.checked} ({rep.percent:.1f}%)")
    for src, (e, n) in sorted(rep.by_source.items()):
        c.out.print(f"  {_e(src)}: {e}/{n}")
    if rep.stale_match:
        c.out.print(
            f"still equal to the last exact version though later changes are unknown: "
            f"{rep.stale_match}"
        )
    if rep.skipped:
        c.out.print("skipped: " + _e(", ".join(f"{k}={n}" for k, n in rep.skipped.items())))
    for i in rep.items:
        if not i.match:
            c.out.print(
                f"  {_e(i.path)}: differs from disk (may be later edits): {_e(i.reason or '')}"
            )


def _retention(days: int | None, is_default: bool) -> str:
    if days is None or is_default:
        return f"{days or 30} days (Claude Code default; older sessions are deleted)"
    return f"{days} days (cleanupPeriodDays in settings.json)"


@app.command("doctor")
def doctor_cmd(ctx: typer.Context, as_json: JsonOpt = False) -> None:
    """Where the logs are, how far back they go, and what may limit recovery."""
    c = _get(ctx, as_json)
    dups = merged = 0
    if (c.claude_dir / "projects").is_dir():
        from unrm.engine import core  # private path: reuse our scan instead of scanning twice

        index = _scan(c)
        dups = index.stats.skipped.get("dup_conflict", 0)
        merged = sum(_spellings(x) > 1 for x in index.files.values())
        r = core.doctor(c.claude_dir, index=index)
    else:
        r = api.doctor(c.claude_dir)
    warnings = list(r.warnings)
    if merged:
        warnings.append(
            f"{merged} file(s) appear in the logs under spellings that differ only by case or "
            "Unicode form; unrm merges them as macOS/Windows do, so if the logs come from "
            "Linux they may be separate files"
        )
    data = {
        "claude_dir": str(r.claude_dir),
        "projects_dir_exists": r.projects_dir_exists,
        "file_history_exists": r.file_history_exists,
        "sessions": r.sessions,
        "transcripts": r.transcripts,
        "oldest": _iso(r.oldest),
        "newest": _iso(r.newest),
        "cc_versions": dict(r.cc_versions),
        "cleanup_period_days": r.cleanup_period_days,
        "cleanup_is_default": r.cleanup_is_default,
        "file_history_missing_backups": r.file_history_missing_backups,
        "warnings": warnings,
        "dup_conflicts": dups,
    }
    if c.json or as_json:
        _emit_json(c, data)
        return
    yn = {True: "yes", False: "no"}
    versions = ", ".join(f"{a} ({n})" for a, n in r.cc_versions.items()) or "—"
    lines = [
        ("claude dir", display_root(r.claude_dir)),
        ("projects folder", yn[r.projects_dir_exists]),
        ("file-history folder", yn[r.file_history_exists]),
        ("sessions", r.sessions),
        ("transcripts", r.transcripts),
        ("oldest log", _short(r.oldest)),
        ("newest log", _short(r.newest)),
        ("Claude Code versions", versions),
        ("log retention", _retention(r.cleanup_period_days, r.cleanup_is_default)),
        ("missing file-history backups", r.file_history_missing_backups),
    ]
    if dups:
        lines.append(("conflicting duplicate records ignored", dups))
    for k, v in lines:
        c.out.print(f"{k}: {_e(v)}")
    c.out.print(tz_label(), style="dim")
    for w in warnings:
        c.out.print(f"[yellow]warning:[/] {_e(w)}")


def _version(value: bool) -> None:
    if value:
        typer.echo(f"unrm {importlib.metadata.version('unrm')}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def root(
    ctx: typer.Context,
    claude_dir: Annotated[
        Path,
        typer.Option(
            "--claude-dir",
            envvar=["UNRM_CLAUDE_DIR", "CLAUDE_CONFIG_DIR"],
            help="Claude Code data folder (read-only). Falls back to $CLAUDE_CONFIG_DIR.",
        ),
    ] = Path("~/.claude"),
    as_json: JsonOpt = False,
    verbose: Annotated[
        int,
        typer.Option(
            "-v",
            "--verbose",
            count=True,
            metavar="",
            show_default=False,
            help="Show full commands and skip/unknown counts (repeatable).",
        ),
    ] = 0,
    no_color: Annotated[bool, _flag("--no-color", "Plain output.")] = False,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version,
            is_eager=True,
            metavar="",
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    color = None if not no_color else False
    c = Ctx(
        claude_dir=Path(os.path.abspath(claude_dir.expanduser())),
        json=as_json,
        verbose=verbose,
        # piped output: don't fold long paths at 80 columns
        out=Console(
            emoji=False,
            no_color=no_color or None,
            force_terminal=color,
            width=None if sys.stdout.isatty() else 1000,
        ),
        err=Console(
            stderr=True,
            emoji=False,
            no_color=no_color or None,
            force_terminal=color,
            width=None if sys.stderr.isatty() else 1000,
        ),
    )
    ctx.obj = c
    if ctx.invoked_subcommand is not None:
        return
    if _stdout_is_tty() and not as_json:
        try:
            from unrm.tui.app import run  # type: ignore[import-not-found,unused-ignore]
        except ImportError:
            pass
        else:
            run(c.claude_dir)
            return
    _list(ctx, False, None, None, None, None, False, removed=False)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        # A non-UTF-8 stream must never crash a command after files are written (RT-33).
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    app(prog_name="unrm")
