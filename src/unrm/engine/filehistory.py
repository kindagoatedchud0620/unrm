"""file-history snapshot/delta records (design §2.6, R2)."""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from unrm.engine.paths import canon

_BLOB_NAME = re.compile(r"[0-9A-Za-z_-][0-9A-Za-z_.@-]*")


def entries(rec: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """(tracking key, backup) pairs of a file-history-snapshot or file-history-delta."""
    if rec.get("type") == "file-history-delta":
        key, b = rec.get("trackingPath"), rec.get("backup")
        if isinstance(key, str) and isinstance(b, dict):
            yield key, b
        return
    snap = rec.get("snapshot")
    backups = snap.get("trackedFileBackups") if isinstance(snap, dict) else None
    if isinstance(backups, dict):
        for key, b in backups.items():
            if isinstance(key, str) and isinstance(b, dict):
                yield key, b


def target(key: str, backup: dict[str, Any], cwd: str | None) -> str | None:
    """The tracked file: join(realParentDir, basename(key)); else key against cwd."""
    rpd = backup.get("realParentDir")
    if isinstance(rpd, str) and rpd:
        base = key.replace("\\", "/").rsplit("/", 1)[-1]
        return canon(rpd.rstrip("/\\") + "/" + base)
    return canon(key, cwd)


def blob_path(claude_dir: Path, session_id: str, name: Any) -> Path | None:
    """file-history/<session>/<name>, refusing names that could leave that folder."""
    if not isinstance(name, str) or not _BLOB_NAME.fullmatch(name) or "/" in session_id:
        return None
    return claude_dir / "file-history" / session_id / name


def blob_state(blob: Path | None, root: str) -> str:
    """Returns "ok", "missing" or "unsafe". A blob must be a regular file (lstat: never a symlink)
    whose real path stays inside root (the resolved file-history dir)."""
    if blob is None:
        return "missing"
    try:
        st = os.lstat(blob)
    except (OSError, ValueError):
        return "missing"
    if not stat.S_ISREG(st.st_mode) or not os.path.realpath(blob).startswith(root + os.sep):
        return "unsafe"
    return "ok"
