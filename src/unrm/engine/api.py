"""Frozen engine API. CLI and TUI code against this module only.

Changing a signature here needs the lead's sign-off (see docs/design.md §3).
Implementations live in sibling modules; the functions below delegate to them.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path


class Source(str, Enum):
    """Where a version's information came from. Ordered roughly best-first."""

    WRITE = "Write"  # tool_use input content / toolUseResult.content
    READ = "Read"  # full-file Read (toolUseResult.file.content, numLines == totalLines)
    ORIGINAL_FILE = "originalFile"  # pre-change full text in an Edit/Write result
    FILE_HISTORY = "file-history"  # ~/.claude/file-history/<session>/<hash16>@vN
    BASH_HEREDOC = "Bash heredoc"  # cat > f <<'EOF' with a quoted delimiter
    EDIT = "Edit"
    MULTI_EDIT = "MultiEdit"
    NOTEBOOK_EDIT = "NotebookEdit"
    STRUCTURED_PATCH = "structuredPatch"
    BASH_EDIT_DIFF = "bashEditDiff"  # toolUseResult.bashEditDiff hunks
    READ_PARTIAL = "Read (range)"
    BASH_RM = "Bash rm"
    BASH_MV = "Bash mv"
    BASH_CP = "Bash cp"
    BASH_UNTRACKED = "Bash (untracked write)"  # sed -i, >, tee, git checkout, scripts...


class Quality(str, Enum):
    EXACT = "exact"  # full bytes known
    PARTIAL = "partial"  # some line ranges known; never presented as exact
    UNKNOWN = "unknown"  # changed by something we can't replay
    ABSENT = "absent"  # file did not exist at this point (removed, or not yet created)


class DiskStatus(str, Enum):
    MATCH = (
        "match"  # on disk, byte-equal to best (newest exact), even if unknown changes came later
    )
    CHANGED = (
        "changed"  # on disk, not byte-equal to an exact best (differs, partial/no best, unreadable)
    )
    MISSING = "missing"  # not on disk now


@dataclass(frozen=True)
class Origin:
    """Where in the logs an event came from. Paths here are local log paths."""

    transcript: Path
    line: int  # 1-based line number in the transcript
    session_id: str
    uuid: str | None
    tool_use_id: str | None
    is_sidechain: bool
    cc_version: str | None  # Claude Code version that wrote the record
    cwd: str | None


@dataclass(frozen=True)
class Version:
    """One state of a file on the timeline."""

    path: str  # canonical absolute path (see design §2.4)
    ts: datetime | None  # aware UTC; None when the record carries no time
    source: Source
    quality: Quality
    content: bytes | None  # may be None even when EXACT (memory budget): use api.content()
    size: int | None = None  # byte length of the state, when known
    sha256: str | None = None  # hex digest of the state, when known
    confirmed: bool = True  # False: tool_use with no result (may never have run); never "best"
    known_lines: tuple[tuple[int, int], ...] = ()  # 1-based inclusive ranges, PARTIAL only
    origin: Origin | None = None  # None for file-history backups without a matching record
    command: str | None = None  # Bash command text, for BASH_* sources
    note: str | None = None  # human reason, e.g. "old_string not found; state unknown"
    warnings: tuple[str, ...] = ()


@dataclass
class FileRecord:
    path: str
    versions: list[Version]  # chronological
    disk: DiskStatus
    best: Version | None  # newest confirmed EXACT, else newest PARTIAL, else None
    last_touched: datetime | None
    sessions: list[str]
    removed_by: Version | None = None  # last BASH_RM / BASH_MV that removed it, if logged
    moved_to: str | None = None
    binary: bool = False  # only seen as image/binary; not rebuildable
    stale_by: Version | None = None  # first UNKNOWN/untracked event after `best`, if any:
    # best is then "exact as of best.ts", not the file's last content. Always surface this.


@dataclass
class ScanStats:
    claude_dir: Path
    transcripts: int = 0
    sessions: int = 0
    lines: int = 0
    parsed: int = 0  # lines that passed the prefilter and were JSON-decoded
    garbled: int = 0  # lines that failed to decode
    duplicates: int = 0  # records dropped by uuid / tool_use_id dedupe
    skipped: Counter[str] = field(default_factory=Counter)  # bash_unparsed, unconfirmed...
    unknown_shapes: Counter[str] = field(default_factory=Counter)  # shown with -v
    cc_versions: Counter[str] = field(default_factory=Counter)
    oldest: datetime | None = None
    newest: datetime | None = None
    seconds: float = 0.0


@dataclass
class Index:
    files: dict[str, FileRecord]
    stats: ScanStats


@dataclass
class Filter:
    project: Path | None = None  # only files under this dir
    since: datetime | None = None  # only files last touched at/after
    before: datetime | None = None  # treat logs as ending here (point-in-time view)


@dataclass
class VerifyItem:
    path: str
    match: bool
    reason: str | None  # redacted: e.g. "length 812 vs 790; first diff at byte 403 (line 17)"


@dataclass
class VerifyReport:
    checked: int
    exact: int
    skipped: Counter[str]  # reason -> count (not exact-sourced, changed by Bash, binary...)
    items: list[VerifyItem]
    by_source: dict[str, tuple[int, int]] = field(default_factory=dict)  # src: (exact, checked)
    stale_match: int = 0  # disk MATCH but newest state not exact; exact + stale_match == matches

    @property
    def percent(self) -> float:
        return 100.0 * self.exact / self.checked if self.checked else 0.0


@dataclass
class DoctorReport:
    claude_dir: Path
    projects_dir_exists: bool
    file_history_exists: bool
    sessions: int
    transcripts: int
    oldest: datetime | None
    newest: datetime | None
    cc_versions: Counter[str]
    cleanup_period_days: int | None  # None = unset in settings.json
    cleanup_is_default: bool
    file_history_missing_backups: int
    warnings: list[str]


# --- functions ---------------------------------------------------------------


# (transcripts_done, transcripts_total). Also called once per decoded record inside a
# transcript, with done unchanged, and once per file while records are built (done == total);
# raise to cancel.
Progress = Callable[[int, int], None]


def scan(claude_dir: Path, flt: Filter | None = None, progress: Progress | None = None) -> Index:
    """Stream every transcript under claude_dir read-only and build the per-file timelines."""
    from unrm.engine import core

    return core.scan(claude_dir, flt, progress)


def content(rec: FileRecord, v: Version) -> bytes | None:
    """Bytes of version v (materialized on demand if not held in memory)."""
    from unrm.engine import core

    return core.content(rec, v)


def version_at(rec: FileRecord, at: datetime | None = None) -> Version | None:
    """Best rebuildable version at or before `at` (newest if None). EXACT beats PARTIAL."""
    from unrm.engine import core

    return core.version_at(rec, at)


def unified_diff(a: Version | None, b: Version, context: int = 3) -> str:
    """Text diff between two versions (a=None means empty). Binary/absent yield a one-line note."""
    from unrm.engine import core

    return core.unified_diff(a, b, context)


def verify(index: Index) -> VerifyReport:
    """For files on disk whose newest version is Claude-sourced EXACT, compare bytes to disk."""
    from unrm.engine import core

    return core.verify(index)


def doctor(claude_dir: Path) -> DoctorReport:
    from unrm.engine import core

    return core.doctor(claude_dir)
