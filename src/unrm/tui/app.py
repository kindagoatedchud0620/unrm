"""Textual TUI: browse rebuildable files, inspect timelines and diffs, restore via safety."""

from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import DataTable, Footer, Input, Label, ProgressBar, Static
from textual.worker import Worker, WorkerCancelled, WorkerState, get_current_worker

from unrm.cli import safety
from unrm.cli.text import (
    best_label,
    clean,
    clean_text,
    disk_label,
    display_root,
    local_ts,
    stale_note,
    warning_notes,
)
from unrm.engine import api
from unrm.engine.api import DiskStatus, FileRecord, Index, Version

FILTERS = ("all", "missing", "changed")
STATUS_ORDER = {DiskStatus.MISSING: 0, DiskStatus.CHANGED: 1, DiskStatus.MATCH: 2}

HELP = """\
unrm keys

  /        focus search (Esc/Enter returns to the list)
  f        cycle filter: all / missing / changed
  m        toggle missing-only filter
  space    mark/unmark file for restore
  r        restore marked files (or the current one)
  enter    on a timeline row: show diff vs previous version
  tab      move between panes
  ?        this help
  q        quit

Search is a case-insensitive substring; a query with * or ? is a glob.
Restores always go to a fresh ./unrm-restored/<timestamp>/ folder.
Partial rebuilds are skipped unless you press p in the restore dialog.
"exact (stale)" = later changes are unknown; the restore gives the older bytes.
"match (stale)" = the file on disk still equals those older bytes.
Times are local.
"""

_ts = local_ts


def matches(path: str, query: str) -> bool:
    q = query.lower()
    if "*" in q or "?" in q:
        return fnmatchcase(path.lower(), q)
    return q in path.lower()


def diff_text(diff: str) -> Text:
    out = Text()
    for line in diff.splitlines():
        style = ""
        if line.startswith(("+++", "---")):
            style = "bold"
        elif line.startswith("+"):
            style = "green"
        elif line.startswith("-"):
            style = "red"
        elif line.startswith("@@"):
            style = "cyan"
        out.append(clean_text(line) + "\n", style=style)
    return out


class HelpScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape,q,question_mark", "dismiss", "Close")]

    def compose(self) -> ComposeResult:
        yield Static(HELP, id="help")


class RestoreScreen(ModalScreen[None]):
    """Shows the plan; on confirm applies it and shows per-item results."""

    BINDINGS = [
        Binding("y", "confirm", "Confirm"),
        Binding("p", "partials", "Include partials"),
        Binding("escape,n,q", "dismiss", "Close"),
    ]

    def __init__(self, plan: safety.RestorePlan, notes: dict[str, str] | None = None) -> None:
        super().__init__()
        self.plan = plan
        self.notes = notes or {}  # path -> extra note (stale)
        self.original = list(plan.items)
        self.partials = sum(1 for i in plan.items if i.partial and i.action in safety.WRITES)
        self.plan.items = safety.skip_partials(plan.items)
        self.results: list[safety.PlannedWrite] | None = None

    def _hint(self) -> str:
        p = ""
        if self.partials and self.plan.items != self.original:
            p = f"   p: also write {self.partials} partial rebuild(s) as .unrm-partial"
        return "y: write these files   n/Esc: cancel" + p

    def compose(self) -> ComposeResult:
        with Vertical(id="restore"):
            root = clean(display_root(self.plan.root))
            yield Label(Text(f"Restore plan → {root}"), id="restore-title")
            yield DataTable(id="plan", cursor_type="row")
            yield Label(self._hint(), id="restore-hint")

    def on_mount(self) -> None:
        self._fill(self.plan.items, with_error=False)

    def action_partials(self) -> None:
        """Second, explicit confirmation for partial rebuilds."""
        if self.results is not None or not self.partials:
            return
        self.plan.items = list(self.original)
        self._fill(self.plan.items, with_error=False)
        self.query_one("#restore-hint", Label).update(self._hint())

    def _fill(self, items: list[safety.PlannedWrite], with_error: bool) -> None:
        t = self.query_one("#plan", DataTable)
        t.clear(columns=True)
        cols = ["target", "action", "reason"] + (["result"] if with_error else [])
        t.add_columns(*cols)
        for it in items:
            reason = "; ".join(x for x in (it.reason, self.notes.get(it.version.path)) if x)
            action = it.action.value
            if it.action == safety.Action.SKIP_PARTIAL:
                action = "partial (press p to include)"
            row = [clean(display_root(it.target)), action, clean(reason)]
            if with_error:
                done = "ok" if it.action in safety.WRITES else "skipped"
                row.append(f"error: {clean(it.error)}" if it.error else done)
            t.add_row(*(Text(c) for c in row))
        t.focus()

    def action_confirm(self) -> None:
        if self.results is not None:
            return
        # confirm=False: the TUI never overwrites (plan has no force, so there are no overwrites).
        self.results = safety.apply_plan(self.plan, confirm=lambda _: False)
        self._fill(self.results, with_error=True)
        errs = sum(1 for r in self.results if r.error)
        ok = sum(1 for r in self.results if r.action in safety.WRITES and not r.error)
        skipped = len(self.results) - ok - errs
        root = clean(display_root(self.plan.root))
        self.query_one("#restore-title", Label).update(
            Text(f"Done → {root}  ({ok} ok, {skipped} skipped, {errs} errors)")
        )
        self.query_one("#restore-hint", Label).update("Esc: close")


class UnrmApp(App[None]):
    TITLE = "unrm"
    CSS = """
    #left { width: 1fr; }
    #right { width: 1fr; }
    #files { height: 1fr; }
    #timeline { height: 1fr; }
    #diff-scroll { height: 1fr; border-top: solid $accent; }
    #status { height: 1; }
    HelpScreen, RestoreScreen { align: center middle; }
    #help { width: 72; height: auto; border: round $accent; padding: 1 2; background: $panel; }
    #restore { width: 90%; height: 80%; border: round $accent; background: $panel; }
    #plan { height: 1fr; }
    """
    BINDINGS = [
        Binding("slash", "focus_search", "Search"),
        Binding("m", "toggle_missing", "Missing"),
        Binding("f", "cycle_filter", "Filter"),
        Binding("space", "mark", "Mark"),
        Binding("r", "restore", "Restore"),
        Binding("question_mark", "help", "Help"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, claude_dir: Path) -> None:
        super().__init__()
        self.claude_dir = claude_dir
        self.index: Index | None = None
        self.filter = "all"
        self.marked: set[str] = set()
        self.current: FileRecord | None = None
        self._progress = (0, 0)  # written by the scan thread, polled by the UI

    def compose(self) -> ComposeResult:
        with Horizontal():
            with Vertical(id="left"):
                yield Input(placeholder="search (substring, or glob with * ?)", id="search")
                yield Label("", id="status")
                yield ProgressBar(id="progress", show_eta=False)
                yield DataTable(id="files", cursor_type="row", zebra_stripes=True)
            with Vertical(id="right"):
                yield DataTable(id="timeline", cursor_type="row")
                with VerticalScroll(id="diff-scroll"):
                    yield Static("Select a version and press Enter to see its diff.", id="diff")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#files", DataTable).add_columns("", "status", "best", "touched", "path")
        self.query_one("#timeline", DataTable).add_columns(
            "time", "source", "quality", "session", "note"
        )
        self.query_one("#status", Label).update("scanning…")
        self._poll = self.set_interval(0.1, self._show_progress)
        self.scan()

    # --- scanning ------------------------------------------------------------

    @work(thread=True, exclusive=True, exit_on_error=False)
    def scan(self) -> Index:
        worker = get_current_worker()

        def cb(done: int, total: int) -> None:
            if worker.is_cancelled:
                raise WorkerCancelled("scan cancelled")
            self._progress = (done, total)

        return api.scan(self.claude_dir, progress=cb)

    def _show_progress(self) -> None:
        done, total = self._progress
        bars = self.query("#progress")  # gone once q has torn the screen down mid-scan
        if bars:
            bars.first(ProgressBar).update(total=total or None, progress=done)

    def on_worker_state_changed(self, event: Worker.StateChanged) -> None:
        if event.worker.name != "scan":
            return
        if event.state == WorkerState.SUCCESS:
            self._poll.stop()
            self.query_one("#progress", ProgressBar).display = False
            self.index = event.worker.result
            self.refresh_files()
            self.query_one("#files", DataTable).focus()
        elif event.state == WorkerState.ERROR:
            self._poll.stop()
            self.query_one("#status", Label).update(
                Text(clean(f"scan failed: {event.worker.error}"))
            )

    # --- file list -----------------------------------------------------------

    def visible_files(self) -> list[FileRecord]:
        if self.index is None:
            return []
        q = self.query_one("#search", Input).value.strip()
        recs = [
            r
            for r in self.index.files.values()
            if (self.filter == "all" or r.disk.value == self.filter)
            and (not q or matches(r.path, q))
        ]
        recs.sort(key=lambda r: r.path)
        recs.sort(key=lambda r: r.last_touched.timestamp() if r.last_touched else 0, reverse=True)
        recs.sort(key=lambda r: STATUS_ORDER[r.disk])  # stable: missing first, then newest
        return recs

    def refresh_files(self) -> None:
        t = self.query_one("#files", DataTable)
        t.clear()
        recs = self.visible_files()
        for r in recs:
            best = best_label(r) or "—"
            mark = "*" if r.path in self.marked else ""
            t.add_row(
                mark, disk_label(r), best, _ts(r.last_touched), Text(clean(r.path)), key=r.path
            )
        total = len(self.index.files) if self.index else 0
        self.query_one("#status", Label).update(
            f"{len(recs)}/{total} files · filter: {self.filter} · marked: {len(self.marked)}"
        )
        if not recs:
            self.show_timeline(None)

    def on_input_changed(self, event: Input.Changed) -> None:
        self.refresh_files()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.query_one("#files", DataTable).focus()

    def on_key(self, event) -> None:  # type: ignore[no-untyped-def]
        if event.key == "escape" and self.focused is self.query_one("#search", Input):
            self.query_one("#files", DataTable).focus()
            event.stop()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.data_table.id == "files" and self.index and event.row_key.value:
            self.show_timeline(self.index.files.get(event.row_key.value))

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "timeline" and self.current is not None:
            self.show_diff(int(event.row_key.value or 0))

    # --- timeline / diff -----------------------------------------------------

    def show_timeline(self, rec: FileRecord | None) -> None:
        self.current = rec
        t = self.query_one("#timeline", DataTable)
        t.clear()
        self.query_one("#diff", Static).update("")
        if rec is None:
            return
        for i, v in enumerate(rec.versions):
            note = "; ".join(x for x in (v.note, *v.warnings) if x)
            if not v.confirmed:
                note = "unconfirmed" + (f"; {note}" if note else "")
            if v is rec.stale_by:
                note = "best is stale from here" + (f"; {note}" if note else "")
            sid = v.origin.session_id[:8] if v.origin else ""
            cells = [_ts(v.ts), v.source.value, v.quality.value, clean(sid), clean(note)]
            style = "dim" if not v.confirmed else ""
            t.add_row(*(Text(c, style=style) for c in cells), key=str(i))

    def show_diff(self, i: int) -> None:
        assert self.current is not None
        vs = self.current.versions
        prev: Version | None = vs[i - 1] if i > 0 else None
        try:
            d = api.unified_diff(prev, vs[i])
        except Exception as e:  # engine bug must not kill the UI
            d = f"(diff failed: {e})"  # rendered through diff_text -> cleaned
        self.query_one("#diff", Static).update(diff_text(d) if d else Text("(no changes)"))
        self.query_one("#diff-scroll", VerticalScroll).scroll_home(animate=False)

    # --- actions -------------------------------------------------------------

    def action_focus_search(self) -> None:
        self.query_one("#search", Input).focus()

    def action_toggle_missing(self) -> None:
        self.filter = "all" if self.filter == "missing" else "missing"
        self.refresh_files()

    def action_cycle_filter(self) -> None:
        self.filter = FILTERS[(FILTERS.index(self.filter) + 1) % len(FILTERS)]
        self.refresh_files()

    def _cursor_path(self) -> str | None:
        t = self.query_one("#files", DataTable)
        if not t.row_count:
            return None
        return t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value

    def action_mark(self) -> None:
        path = self._cursor_path()
        if path is None:
            return
        self.marked ^= {path}
        t = self.query_one("#files", DataTable)
        t.update_cell(path, t.ordered_columns[0].key, "*" if path in self.marked else "")
        t.action_cursor_down()
        self.query_one("#status", Label).update(
            f"{t.row_count}/{len(self.index.files) if self.index else 0} files · "
            f"filter: {self.filter} · marked: {len(self.marked)}"
        )

    def action_restore(self) -> None:
        if self.index is None:
            return
        cur = self._cursor_path()
        paths = sorted(self.marked) or ([cur] if cur else [])
        recs = [self.index.files[p] for p in paths]
        versions = [safety.with_content(r, r.best) for r in recs if r.best is not None]
        if not versions:
            self.notify("Nothing rebuildable selected.", severity="warning")
            return
        try:
            plan = safety.plan_restore(versions, claude_dir=self.claude_dir)
        except Exception as e:
            self.notify(clean(f"Could not plan restore: {e}"), severity="error", markup=False)
            return
        notes = {
            r.path: "; ".join(x for x in (stale_note(r, full=False), *warning_notes(r.best)) if x)
            for r in recs
            if r.best
        }
        self.push_screen(RestoreScreen(plan, notes))

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    async def action_quit(self) -> None:
        self.workers.cancel_all()
        self.exit()


def run(claude_dir: Path) -> None:
    UnrmApp(claude_dir).run()
