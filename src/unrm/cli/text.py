"""Display helpers shared by the CLI and TUI. Log strings are untrusted: never print them raw."""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime

from unrm.engine.api import FileRecord, Version

# C0, DEL, C1, bidi marks/embeddings/overrides/isolates, Arabic letter mark
_UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f؜‎‏‪-‮⁦-⁩]")
_UNSAFE_TEXT = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f؜‎‏‪-‮⁦-⁩]")


def _vis(m: re.Match[str]) -> str:
    o = ord(m.group())
    return f"\\x{o:02x}" if o < 0x100 else f"\\u{o:04x}"


def clean(s: str) -> str:
    """One-line display form: control and bidi characters become visible escapes."""
    return _UNSAFE.sub(_vis, s)


def clean_text(s: str) -> str:
    """Multi-line display form (diffs): keeps newlines and tabs, drops CR before LF."""
    return _UNSAFE_TEXT.sub(_vis, s.replace("\r\n", "\n"))


def local_ts(dt: datetime | None) -> str:
    return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S") if dt else "—"


def tz_label() -> str:
    now = datetime.now().astimezone()
    off = now.strftime("%z")
    return f"times are local ({now.tzname()}, UTC{off[:3]}:{off[3:]})"


def what(v: Version) -> str:
    return f"`{v.command}`" if v.command else v.source.value


def best_label(rec: FileRecord) -> str | None:
    if rec.best is None:
        return None
    return rec.best.quality.value + (" (stale)" if rec.stale_by else "")


def stale_note(rec: FileRecord) -> str | None:
    s = rec.stale_by
    return f"older than last change ({what(s)} at {local_ts(s.ts)})" if s else None


def display_root(p: object) -> str:
    """Root path for humans: undo the macOS /private alias so it matches log paths."""
    s = str(p)
    if sys.platform == "darwin":
        for top in ("/tmp", "/var", "/etc"):
            real = "/private" + top
            if (s == real or s.startswith(real + "/")) and os.path.realpath(top) == real:
                return top + s[len(real) :]
    return s
