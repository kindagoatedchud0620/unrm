"""Typer commands. Engine access goes through unrm.engine.api only (attribute lookups, so
tests can monkeypatch it); every write goes through unrm.cli.safety."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from unrm.cli import safety
from unrm.engine import api
from unrm.engine.api import DiskStatus, FileRecord, Filter, Index, Quality, Version

OK, NOTHING, USAGE, REFUSED, PARTIAL_ONLY = 0, 1, 2, 3, 4

app = typer.Typer(
    add_completion=False,
    no_args_is_help=False,
    help="Get back files Claude Code wrote, edited or read, from its local logs.",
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
    m = _REL.match(s)
    if m:
        now = now or datetime.now(timezone.utc)
        return now - timedelta(**{_UNITS[m.group(2)]: int(m.group(1))})
    try:
        dt = datetime.fromisoformat(s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s)
    except ValueError:
        msg = f"can't read time {value!r}: use ISO-8601, YYYY-MM-DD or 3h/2d"
        raise typer.BadParameter(msg) from None
    if dt.tzinfo is None:
        dt = dt.astimezone()  # naive = local time
    return dt.astimezone(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _short(dt: datetime | None) -> str:
    return dt.astimezone().strftime("%Y-%m-%d %H:%M") if dt else "—"


def _session(v: Version | None) -> str | None:
    return v.origin.session_id if v and v.origin else None


def _get(ctx: typer.Context) -> Ctx:
    obj = ctx.find_object(Ctx)
    assert obj is not None
    return obj


def _emit_json(c: Ctx, data: Any) -> None:
    c.out.file.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _scan(c: Ctx, flt: Filter | None = None) -> Index:
    if not c.claude_dir.is_dir():
        c.err.print(f"unrm: claude dir not found: {escape(str(c.claude_dir))}")
        raise typer.Exit(USAGE)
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
                c.err.print(f"{name}: {escape(pairs)}")
    return index


def _has_glob(p: str) -> bool:
    return any(ch in p for ch in "*?[")


def _matches(path: str, pattern: str) -> bool:
    """Exact path, a directory prefix, or a glob (no '/' -> matched against the basename)."""
    if _has_glob(pattern):
        if "/" not in pattern:
            return fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], pattern)
        if not pattern.startswith("/") and not re.match(r"^[A-Za-z]:", pattern):
            pattern = os.path.join(os.getcwd(), pattern).replace(os.sep, "/")
        return fnmatch.fnmatchcase(path, pattern)
    if path == pattern:
        return True
    full = os.path.normpath(os.path.abspath(pattern)).replace(os.sep, "/")
    return path == full or path.startswith(full.rstrip("/") + "/")


def _best_label(rec: FileRecord) -> str | None:
    return rec.best.quality.value if rec.best else None


def _removed_text(rec: FileRecord) -> str | None:
    v = rec.removed_by
    if not v:
        return None
    what = f"`{v.command}`" if v.command else v.source.value
    sess = (_session(v) or "?")[:8]
    return f"removed by {what} in session {sess} at {_short(v.ts)}"


def _file_json(rec: FileRecord) -> dict[str, Any]:
    rb = rec.removed_by
    return {
        "path": rec.path,
        "disk": rec.disk.value,
        "best": _best_label(rec),
        "best_source": rec.best.source.value if rec.best else None,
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
        recs = [r for r in recs if _matches(r.path, glob)]
    return sorted(recs, key=lambda r: r.path)


def _print_files(c: Ctx, recs: list[FileRecord], removed: bool) -> None:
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
            escape(r.path),
            r.disk.value,
            _best_label(r) or "—",
            _short(r.last_touched),
            (r.sessions[-1] if r.sessions else "—")[:8],
        ]
        if removed:
            row.append(escape(_removed_text(r) or ""))
        t.add_row(*row)
    c.out.print(t)
    c.err.print(f"{len(recs)} file(s)")


JsonOpt = Annotated[bool, typer.Option("--json", help="Machine-readable output.")]
ProjectOpt = Annotated[Path | None, typer.Option("--project", help="Only files under this folder.")]
SinceOpt = Annotated[str | None, typer.Option("--since", help="Touched at/after T.")]
BeforeOpt = Annotated[str | None, typer.Option("--before", help="View logs as of T.")]
GlobOpt = Annotated[str | None, typer.Option("--glob", help="Path or basename glob.")]


def _list(
    ctx: typer.Context,
    missing: bool,
    glob: str | None,
    project: Path | None,
    since: str | None,
    before: str | None,
    as_json: bool,
    removed: bool,
) -> None:
    c = _get(ctx)
    flt = Filter(
        project=Path(os.path.abspath(project)) if project else None,
        since=parse_time(since),
        before=parse_time(before),
    )
    recs = _select(_scan(c, flt), missing, glob)
    if c.json or as_json:
        _emit_json(c, {"files": [_file_json(r) for r in recs]})
    else:
        _print_files(c, recs, removed)
    if not recs:
        raise typer.Exit(NOTHING)


# --- commands ----------------------------------------------------------------


@app.command("list")
def list_cmd(
    ctx: typer.Context,
    missing: Annotated[bool, typer.Option("--missing", help="Only files not on disk.")] = False,
    glob: GlobOpt = None,
    project: ProjectOpt = None,
    since: SinceOpt = None,
    before: BeforeOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Every file found in the logs."""
    _list(ctx, missing, glob, project, since, before, as_json, removed=False)


@app.command("missing")
def missing_cmd(
    ctx: typer.Context,
    glob: GlobOpt = None,
    project: ProjectOpt = None,
    since: SinceOpt = None,
    before: BeforeOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Files no longer on disk, with what removed them when logged. Alias: deleted."""
    _list(ctx, True, glob, project, since, before, as_json, removed=True)


app.command("deleted", hidden=True, help="Alias for missing.")(missing_cmd)


def _find_one(c: Ctx, index: Index, path: str) -> FileRecord:
    recs = [r for r in index.files.values() if _matches(r.path, path)]
    if not recs and not _has_glob(path):
        recs = [r for r in index.files.values() if r.path.endswith("/" + path.lstrip("/"))]
    exact = [r for r in recs if r.path in (path, os.path.abspath(path))]
    if len(exact) == 1 or len(recs) == 1:
        return (exact or recs)[0]
    if not recs:
        c.err.print(f"unrm: no file in the logs matches {escape(path)}")
    else:
        c.err.print(f"unrm: {len(recs)} files match {escape(path)}; be more specific:")
        for r in sorted(recs, key=lambda r: r.path)[:20]:
            c.err.print(f"  {escape(r.path)}")
    raise typer.Exit(NOTHING)


@app.command("show")
def show_cmd(
    ctx: typer.Context,
    path: Annotated[str, typer.Argument(help="File path (or unique suffix).")],
    at: Annotated[str | None, typer.Option("--at", help="Only versions at/before T.")] = None,
    diff: Annotated[bool, typer.Option("--diff/--no-diff", help="Diffs between versions.")] = True,
    as_json: JsonOpt = False,
) -> None:
    """Timeline of one file."""
    c = _get(ctx)
    at_dt = parse_time(at)
    rec = _find_one(c, _scan(c), path)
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
    c.out.print(f"[bold]{escape(rec.path)}[/]  {rec.disk.value}  best: {_best_label(rec) or '—'}")
    if rec.removed_by:
        c.out.print(escape(_removed_text(rec) or ""))
    t = Table(box=None, header_style="bold")
    for col in ("ts", "source", "quality", "session", "note"):
        t.add_column(col, overflow="fold")
    for v, row in zip(versions, rows, strict=True):
        note = v.note or (v.command or "")
        if not v.confirmed:
            note = ("unconfirmed; " + note).strip("; ")
        mark = " *" if v is chosen else ""
        t.add_row(
            _short(v.ts), v.source.value, v.quality.value + mark, (row["session"] or "—")[:8],
            escape(note),
        )  # fmt: skip
    c.out.print(t)
    if chosen is not None:
        c.out.print("* = version `unrm restore` would use")
    if diff:
        for v, row in zip(versions, rows, strict=True):
            if row["diff"]:
                c.out.print(f"\n[bold]{_short(v.ts)} {v.source.value}[/]")
                c.out.print(escape(row["diff"]), highlight=False)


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


def _print_plan(c: Ctx, plan: safety.RestorePlan, items: list[safety.PlannedWrite]) -> None:
    c.out.print(f"output folder: {escape(str(plan.root))}")
    t = Table(box=None, header_style="bold")
    for col in ("path", "action", "target", "note"):
        t.add_column(col, overflow="fold")
    for i in items:
        note = i.error or i.reason or ""
        target = str(i.target) if i.action in safety.WRITES else ""
        t.add_row(escape(i.version.path), i.action.value, escape(target), escape(note))
    c.out.print(t)


def _stdin_is_tty() -> bool:
    return sys.stdin.isatty()


def _stdout_is_tty() -> bool:
    return sys.stdout.isatty()


@app.command("restore")
def restore_cmd(
    ctx: typer.Context,
    paths: Annotated[list[str], typer.Argument(help="Paths, folders or globs.")],
    at: Annotated[str | None, typer.Option("--at", help="Restore the state at T.")] = None,
    to: Annotated[Path | None, typer.Option("--to", help="Output folder.")] = None,
    in_place: Annotated[
        bool, typer.Option("--in-place", help="Recreate missing files at their paths.")
    ] = False,
    project: Annotated[
        Path | None, typer.Option("--project", help="Required with --in-place.")
    ] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Show the plan only.")] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Allow overwrites (asks per file).")
    ] = False,
    yes_partial: Annotated[
        bool, typer.Option("--yes-partial", help="Also write partial rebuilds.")
    ] = False,
    as_json: JsonOpt = False,
) -> None:
    """Rebuild files into a fresh ./unrm-restored/<time>/ folder (or --to / --in-place)."""
    c = _get(ctx)
    if in_place and project is None:
        raise typer.BadParameter("--in-place requires --project", param_hint="--project")
    if in_place and to is not None:
        raise typer.BadParameter("--in-place and --to can't be combined", param_hint="--to")
    if force and not dry_run and not _stdin_is_tty():
        c.err.print("unrm: --force needs an interactive terminal to confirm each overwrite")
        raise typer.Exit(REFUSED)
    at_dt = parse_time(at)
    index = _scan(c)
    recs = sorted(
        {r.path: r for r in index.files.values() if any(_matches(r.path, p) for p in paths)}
        .values(),
        key=lambda r: r.path,
    )  # fmt: skip
    if not recs:
        c.err.print("unrm: nothing in the logs matches")
        raise typer.Exit(NOTHING)
    versions: list[Version] = []
    for r in recs:
        v = api.version_at(r, at_dt)
        if v is None:  # keep it in the plan so the user sees why
            v = r.versions[-1] if r.versions else None
        if v is not None:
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
        c.err.print(f"unrm: {escape(str(e))}")
        raise typer.Exit(REFUSED) from None
    if not yes_partial:
        plan.items = [
            safety.PlannedWrite(
                i.version, i.target, safety.Action.SKIP_NO_CONTENT, True,
                "partial rebuild; pass --yes-partial to write it",
            )
            if i.partial and i.action in safety.WRITES
            else i
            for i in plan.items
        ]  # fmt: skip
    items = plan.items
    if not dry_run:
        items = safety.apply_plan(plan, confirm=_make_confirm(c))
    if c.json or as_json:
        _emit_json(c, _plan_json(plan, items, dry_run))
    else:
        _print_plan(c, plan, items)
    raise typer.Exit(_restore_code(items))


def _restore_code(items: list[safety.PlannedWrite]) -> int:
    done = [i for i in items if i.action in safety.WRITES and not i.error]
    refused = {safety.Action.SKIP_UNSAFE, safety.Action.SKIP_CLAUDE_DIR, safety.Action.SKIP_EXISTS}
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
            f"overwrite {item.target}? (a .unrm-bak copy is kept) [y/N/a]",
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
    c = _get(ctx)
    rep = api.verify(_scan(c))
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
    else:
        c.out.print(f"exact match: {rep.exact}/{rep.checked} ({rep.percent:.1f}%)")
        for src, (e, n) in sorted(rep.by_source.items()):
            c.out.print(f"  {escape(src)}: {e}/{n}")
        if rep.stale_match:
            c.out.print(f"newest unknown but disk still equals last exact: {rep.stale_match}")
        if rep.skipped:
            c.out.print("skipped: " + escape(", ".join(f"{k}={n}" for k, n in rep.skipped.items())))
        for i in rep.items:
            if not i.match:
                c.out.print(f"  mismatch {escape(i.path)}: {escape(i.reason or '')}")
    if rep.checked == 0:
        raise typer.Exit(NOTHING)


@app.command("doctor")
def doctor_cmd(ctx: typer.Context, as_json: JsonOpt = False) -> None:
    """Where the logs are, how far back they go, and what may limit recovery."""
    c = _get(ctx)
    if c.verbose and (c.claude_dir / "projects").is_dir():
        from unrm.engine import core  # private path: reuse the -v scan instead of scanning twice

        r = core.doctor(c.claude_dir, index=_scan(c))
    else:
        r = api.doctor(c.claude_dir)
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
        "warnings": r.warnings,
    }
    if c.json or as_json:
        _emit_json(c, data)
        return
    for k, v in data.items():
        if k == "warnings":
            continue
        if isinstance(v, dict):
            v = ", ".join(f"{a} ({n})" for a, n in v.items()) or "—"
        c.out.print(f"{k.replace('_', ' ')}: {escape(str(v if v is not None else '—'))}")
    for w in r.warnings:
        c.out.print(f"[yellow]warning:[/] {escape(w)}")


@app.callback(invoke_without_command=True)
def root(
    ctx: typer.Context,
    claude_dir: Annotated[
        Path,
        typer.Option(
            "--claude-dir", envvar="UNRM_CLAUDE_DIR", help="Claude Code data folder (read-only)."
        ),
    ] = Path("~/.claude"),
    as_json: JsonOpt = False,
    verbose: Annotated[
        int, typer.Option("-v", "--verbose", count=True, help="Show skip/unknown counts.")
    ] = 0,
    no_color: Annotated[bool, typer.Option("--no-color", help="Plain output.")] = False,
) -> None:
    color = None if not no_color else False
    c = Ctx(
        claude_dir=Path(os.path.abspath(claude_dir.expanduser())),
        json=as_json,
        verbose=verbose,
        # piped output: don't fold long paths at 80 columns
        out=Console(
            no_color=no_color or None,
            force_terminal=color,
            width=None if sys.stdout.isatty() else 1000,
        ),
        err=Console(stderr=True, no_color=no_color or None, force_terminal=color),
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
    app(prog_name="unrm")
