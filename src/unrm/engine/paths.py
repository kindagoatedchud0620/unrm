"""Canonical path keys (design §2.4, R12). Lexical only: log paths are untrusted, never resolved."""

from __future__ import annotations

import ntpath
import posixpath
import re
import sys
import unicodedata
from pathlib import PureWindowsPath

_WIN_ABS = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")
_ALIASES = ("/private/var", "/private/tmp", "/private/etc")
FOLD = sys.platform in ("darwin", "win32")  # case/normalization-insensitive filesystems


def is_windows(path: str) -> bool:
    return bool(_WIN_ABS.match(path))


def canon(path: str, cwd: str | None = None) -> str | None:
    """Absolute canonical key for `path` (relative ones joined to cwd), or None if unusable."""
    if not path or "\x00" in path or (cwd and "\x00" in cwd):
        return None
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:  # lone surrogates
        return None
    if path.startswith("\\\\?\\"):
        path = path[4:]
    if is_windows(path) or (cwd and is_windows(cwd) and not path.startswith("/")):
        if not is_windows(path):
            if not cwd:
                return None
            path = ntpath.join(cwd, path)
        wp = PureWindowsPath(ntpath.normpath(path))
        # shortcut: UNC paths (\\host\share) are skipped, since "//host/share" would collide with
        # POSIX keys; map them to a distinct key form if Windows users report them.
        if not re.fullmatch(r"[A-Za-z]:", wp.drive):
            return None
        return wp.as_posix()
    if not path.startswith("/"):
        if not cwd or not cwd.startswith("/"):
            return None
        path = posixpath.join(cwd, path)
    p = posixpath.normpath(path)
    if p.startswith("//"):
        p = "/" + p.lstrip("/")
    for alias in _ALIASES:
        if p == alias or p.startswith(alias + "/"):
            return p[len("/private") :]
    return p


def group_key(key: str) -> str:
    """Keys that name the same file on this OS share a group key (NFC+casefold on darwin/win32)."""
    if is_windows(key):
        return unicodedata.normalize("NFC", key).casefold()
    return unicodedata.normalize("NFC", key).casefold() if FOLD else key


def under(key: str, prefix: str) -> bool:
    """True if group key `key` is strictly inside directory group key `prefix`."""
    return key.startswith(prefix.rstrip("/") + "/")
