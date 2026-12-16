"""Display helpers shared by the CLI and TUI. Log strings are untrusted: never print them raw."""

from __future__ import annotations

import os
import re
import sys
import unicodedata
from datetime import datetime

from unrm.engine.api import DiskStatus, FileRecord, Version

# Anything outside printable ASCII is checked by category: Cc (C0/C1), Cf (bidi, zero-width,
# BOM, tag chars), Cs (lone surrogates), Zl/Zp (line/paragraph separators) become escapes.
_NON_ASCII = re.compile("[^\x20-\x7e]")
_NON_ASCII_TEXT = re.compile("[^\x20-\x7e\n\t]")
_HIDDEN = frozenset(("Cc", "Cf", "Cs", "Zl", "Zp"))


def _vis(m: re.Match[str]) -> str:
    ch = m.group()
    if unicodedata.category(ch) not in _HIDDEN:
        return ch
    o = ord(ch)
    return f"\\x{o:02x}" if o < 0x100 else f"\\u{o:04x}" if o < 0x10000 else f"\\U{o:08x}"


def clean(s: str) -> str:
    """One-line display form: control, format and invisible characters become escapes."""
    return _NON_ASCII.sub(_vis, s)


def clean_text(s: str) -> str:
    """Multi-line display form (diffs): keeps newlines and tabs, drops CR before LF."""
    return _NON_ASCII_TEXT.sub(_vis, s.replace("\r\n", "\n"))


def local_ts(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    try:
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError):  # Windows can't localize dates outside 1970..3000
        return dt.strftime("%Y-%m-%d %H:%M:%S %Z")


def tz_label() -> str:
    now = datetime.now().astimezone()
    off = now.strftime("%z")
    return f"times are local ({now.tzname()}, UTC{off[:3]}:{off[3:]})"


CMD_WIDTH = 60  # FT#3: real removing commands have a median of 828 characters


def cmd_view(cmd: str, full: bool = True) -> str:
    """The command, or (not full) its first line cut to CMD_WIDTH visible characters with "…".
    Cleans before cutting: escapes count toward the width, so a cut can only split printable
    escape text, never bring back a raw control byte. Full mode returns raw text (callers clean)."""
    if full:
        return cmd
    lines = cmd.strip().splitlines() or [""]
    first = clean(lines[0])
    if len(lines) == 1 and len(first) <= CMD_WIDTH:
        return first
    return first[: CMD_WIDTH - 1] + "…"


def what(v: Version, full: bool = True) -> str:
    return f"`{cmd_view(v.command, full)}`" if v.command else v.source.value


def best_label(rec: FileRecord) -> str | None:
    if rec.best is None:
        return None
    return (
        rec.best.quality.value
        + (" (stale)" if rec.stale_by else "")
        + (" (!)" if rec.best.warnings else "")
    )


def disk_label(rec: FileRecord) -> str:
    """Status column text; "(stale)" marks a disk equal to a best that unknown changes followed."""
    stale = rec.disk is DiskStatus.MATCH and rec.stale_by is not None
    return rec.disk.value + (" (stale)" if stale else "")


def warning_notes(v: Version) -> list[str]:
    return [f"warning: {w}" for w in v.warnings]


def stale_note(rec: FileRecord, full: bool = True) -> str | None:
    s = rec.stale_by
    return f"older than last change ({what(s, full)} at {local_ts(s.ts)})" if s else None


def display_root(p: object) -> str:
    """Root path for humans: undo the macOS /private alias so it matches log paths."""
    s = str(p)
    if sys.platform == "darwin":
        for top in ("/tmp", "/var", "/etc"):
            real = "/private" + top
            if (s == real or s.startswith(real + "/")) and os.path.realpath(top) == real:
                return top + s[len(real) :]
    return s
