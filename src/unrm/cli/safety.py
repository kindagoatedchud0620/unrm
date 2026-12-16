"""Restore safety layer (frozen API; implemented by cli-builder). The TUI restores only via this.

Rules (CLAUDE.md §4-5): never destroy data; default output is a fresh ./unrm-restored/<ts>/;
--in-place only creates missing files; overwrite needs force + interactive confirm;
every log path is untrusted and must land inside the chosen root.

Callers must hand plan_restore versions whose bytes are loaded (see with_content):
Version.content may be None to bound engine memory, and the planner never reads logs.
"""

from __future__ import annotations

import contextlib
import errno
import os
import re
import secrets
import stat
import sys
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum
from pathlib import Path, PureWindowsPath

from unrm.engine import api
from unrm.engine.api import FileRecord, Quality, Version
from unrm.engine.paths import canon


class Action(str, Enum):
    CREATE = "create"
    OVERWRITE = "overwrite"  # only with force=True and confirm() returning True
    SKIP_EXISTS = "skip: exists"
    SKIP_UNSAFE = "skip: unsafe path"
    SKIP_NO_CONTENT = "skip: nothing rebuildable"
    SKIP_PARTIAL_IN_PLACE = "skip: partial rebuild not written in place"
    SKIP_CLAUDE_DIR = "skip: target inside claude dir"
    SKIP_PARTIAL = "skip: partial (use --yes-partial)"


@dataclass(frozen=True)
class PlannedWrite:
    version: Version
    target: Path  # absolute destination
    action: Action
    partial: bool  # True -> target name gets ".unrm-partial" suffix
    reason: str | None = None
    error: str | None = None  # set by apply_plan if the write failed


@dataclass
class RestorePlan:
    root: Path
    in_place: bool
    items: list[PlannedWrite]
    fresh: bool = False  # apply_plan must create root itself and fail if it exists
    claude_dir: Path | None = None  # re-checked by apply_plan
    root_id: tuple[int, int] | None = None  # (st_dev, st_ino) of root at plan time, if it existed
    # --to missing at plan time: its nearest existing ancestor and that dir's (st_dev, st_ino)
    anchor: tuple[Path, tuple[int, int]] | None = None
    # <ts> of a fresh default root; apply_plan retries <stamp>-2..-99 if mkdir loses a race (RT-35)
    stamp: str | None = None


WRITES = (Action.CREATE, Action.OVERWRITE)
PARTIAL_SUFFIX = ".unrm-partial"
MAX_NAME_BYTES = 255

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)
# POSIX: walk with dir_fd + O_NOFOLLOW. Elsewhere (Windows): lstat each component.
_HAS_DIR_FD = bool(_O_NOFOLLOW and _O_DIRECTORY) and os.open in os.supports_dir_fd
_FOLD_CASE = sys.platform in ("darwin", "win32")

_BAD_CHARS = set(':<>"|?*\\')
_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9]|LPT[1-9])(\..*)?$", re.I)
_DRIVE = re.compile(r"^[A-Za-z]:")


# --- path mapping ------------------------------------------------------------


def _pct(ch: str) -> str:
    return "".join(f"%{b:02X}" for b in ch.encode("utf-8"))


def _escape(name: str) -> str:
    """Make one path component portable: %XX for Windows-hostile names and characters."""
    out = "".join(_pct(c) if c in _BAD_CHARS or ord(c) < 32 or ord(c) == 127 else c for c in name)
    stripped = out.rstrip(". ")
    if stripped != out:
        out = stripped + "".join(_pct(c) for c in out[len(stripped) :])
    if _RESERVED.match(out):
        out = _pct(out[0]) + out[1:]
    return out


def _components(original: str) -> list[str] | None:
    """Split an untrusted path into raw components (anchor mapped to C / UNC/host/share)."""
    s = original
    if s.startswith(("\\\\?\\", "//?/")):
        s = s[4:]
        if s[:4].upper() in ("UNC\\", "UNC/"):
            s = "\\\\" + s[4:]
    head: list[str] = []
    if _DRIVE.match(s) or s.startswith("\\\\"):
        drive = PureWindowsPath(s).drive
        if drive.startswith("\\\\"):
            head = ["UNC", *drive.lstrip("\\").split("\\", 1)]
        elif drive:
            head = [drive[0].upper()]
        rest = re.split(r"[\\/]", s[len(drive) :])
    else:
        rest = s.split("/")
    parts = head + [c for c in rest if c not in ("", ".")]
    # strict: any ".." (even one that would normalize away) is refused
    if not parts or any(c in ("", "..") for c in parts):
        return None
    return parts


def _inside(path: str, root: str) -> bool:
    """True if path is strictly below root (both already absolute/real)."""
    try:
        return path != root and os.path.commonpath([path, root]) == root
    except ValueError:  # different drives
        return False


def _at_or_under(path: Path, top: Path) -> bool:
    for p, t in (
        (_key(os.path.abspath(path)), _key(os.path.abspath(top))),
        (_key(os.path.realpath(path)), _key(os.path.realpath(top))),
    ):
        if p == t or _inside(p, t):
            return True
    return False


def _is_link(st: os.stat_result) -> bool:
    attrs = getattr(st, "st_file_attributes", 0)
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return stat.S_ISLNK(st.st_mode) or bool(attrs & reparse)


def safe_target(root: Path, original_path: str) -> Path | None:
    """Map an untrusted log path to a path inside root, or None if it can't be made safe."""
    if not original_path or "\x00" in original_path:
        return None
    try:
        original_path.encode("utf-8")
    except UnicodeEncodeError:  # lone surrogates
        return None
    parts = _components(original_path)
    if parts is None:
        return None
    names = [_escape(c) for c in parts]
    if any(len(n.encode("utf-8")) > MAX_NAME_BYTES for n in names):
        return None
    root_abs = os.path.abspath(root)
    target = os.path.join(root_abs, *names)
    if not _inside(os.path.realpath(target), os.path.realpath(root_abs)):
        return None
    # refuse if any existing component below root is a symlink / reparse point / non-dir
    cur = root_abs
    for i, n in enumerate(names):
        cur = os.path.join(cur, n)
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            break
        except OSError:
            return None
        if _is_link(st) or (i < len(names) - 1 and not stat.S_ISDIR(st.st_mode)):
            return None
    return Path(target)


def user_paths(arg: str) -> list[str]:
    """Absolute forms a user path argument may name: abspath, realpath and, for a relative arg,
    joined to $PWD when that is the cwd (the logical path through a symlinked folder)."""
    out = [os.path.abspath(arg)]
    with contextlib.suppress(OSError, ValueError):  # ValueError: embedded NUL
        out.append(os.path.realpath(arg))
    pwd = os.environ.get("PWD")
    if pwd and not os.path.isabs(arg) and _same_dir(pwd, os.curdir):
        out.append(os.path.join(pwd, arg))
    return list(dict.fromkeys(out))


def _same_dir(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


def _in_place_target(project: Path, original: str) -> Path | None:
    """The original path itself, if it is a plain path strictly under project."""
    if not original or "\x00" in original or not os.path.isabs(original):
        return None
    if os.name != "nt" and (_DRIVE.match(original) or original.startswith("\\\\")):
        return None  # a Windows path in POSIX logs can't be in place
    norm = os.path.normpath(original)
    proj = os.path.abspath(project)
    # log keys are canonical (/private/tmp -> /tmp) and may use a symlinked folder's logical
    # path: also try those forms of project when they are the same folder
    forms = [os.path.normpath(k) for k in map(canon, user_paths(str(project))) if k]
    same = [b for b in forms if _same_dir(b, proj)]
    for base in dict.fromkeys((proj, os.path.realpath(project), *same)):
        if not _inside(norm, base):
            continue
        rel = os.path.relpath(norm, base)
        t = safe_target(Path(proj), rel.replace(os.sep, "/"))
        if t is not None and str(t) == os.path.join(proj, rel):  # no escaping needed
            return t
    return None


# --- planning ----------------------------------------------------------------


def with_content(rec: FileRecord, v: Version) -> Version:
    """v with bytes loaded via api.content() when the engine held them back."""
    if v.content is not None:
        return v
    data = api.content(rec, v)
    return v if data is None else replace(v, content=data)


def _key(p: Path | str) -> str:
    k = unicodedata.normalize("NFC", str(p))
    return k.casefold() if _FOLD_CASE else k


def _in_the_way(root: Path, original: str) -> tuple[Path, Path] | None:
    """(would-be target, blocking file) if a regular file sits where a folder is needed."""
    parts = _components(original)
    if parts is None:
        return None
    names = [_escape(c) for c in parts]
    cur = os.path.abspath(root)
    for n in names[:-1]:
        cur = os.path.join(cur, n)
        try:
            st = os.lstat(cur)
        except OSError:  # includes a missing component
            return None
        if not stat.S_ISDIR(st.st_mode):
            # symlinks and special files keep the generic message: refusing them is a rule
            return (
                (Path(os.path.join(os.path.abspath(root), *names)), Path(cur))
                if stat.S_ISREG(st.st_mode)
                else None
            )
    return None


def _name_ok(p: Path) -> bool:
    return len(p.name.encode("utf-8")) <= MAX_NAME_BYTES


def plan_restore(
    versions: list[Version],
    *,
    claude_dir: Path,
    to: Path | None = None,
    in_place: bool = False,
    project: Path | None = None,  # required when in_place=True
    force: bool = False,
    now: str | None = None,
) -> RestorePlan:
    """Pure: decide every target and action. Touches the filesystem only to stat().

    Refuses any target at/under claude_dir in every mode. Resolves target collisions
    (case/NFC/file-vs-dir) with a ".unrm-dupN" suffix.
    Raises ValueError (in_place without project, or with to) and FileExistsError (fresh
    default root already exists).
    """
    now = now or datetime.now().strftime("%Y%m%d-%H%M%S")
    fresh = False
    if in_place:
        if project is None:
            raise ValueError("--in-place requires --project")
        if to is not None:
            raise ValueError("--in-place and --to can't be combined")
        root = Path(os.path.abspath(project))
    elif to is not None:
        root = Path(os.path.abspath(to))
    else:
        base = Path(os.path.abspath("unrm-restored"))
        fresh = True
        # same-second restores get "-2", "-3"...; apply_plan creates the root with mkdir and,
        # if it loses a race, moves on to the next free name
        names = [now] + [f"{now}-{n}" for n in range(2, 100)]
        free = [base / n for n in names if not os.path.lexists(base / n)]
        if not free:
            raise FileExistsError(f"output folders already exist: {base / now}[-2..-99]")
        root = free[0]

    items: list[PlannedWrite | None] = []
    pending: list[tuple[int, Version, Path, bool]] = []  # survivors of the per-item checks
    root_in_claude = _at_or_under(root, claude_dir)
    for v in versions:
        partial = v.quality == Quality.PARTIAL

        def skip(
            action: Action, reason: str, target: Path = root, v: Version = v, p: bool = partial
        ) -> None:
            items.append(PlannedWrite(v, target, action, p, reason))

        if root_in_claude:
            skip(Action.SKIP_CLAUDE_DIR, "output folder is inside the claude dir")
            continue
        t = _in_place_target(project or root, v.path) if in_place else safe_target(root, v.path)
        if t is None:
            blocked = None if in_place else _in_the_way(root, v.path)
            if blocked:  # RT-38: name the blocking file and the real target, not the root
                skip(Action.SKIP_UNSAFE, f"a file is in the way at {blocked[1]}", blocked[0])
                continue
            where = "outside --project or " if in_place else ""
            skip(Action.SKIP_UNSAFE, f"path is {where}not safe to write")
            continue
        if _at_or_under(t, claude_dir):
            skip(Action.SKIP_CLAUDE_DIR, "target is inside the claude dir", t)
            continue
        if v.quality not in (Quality.EXACT, Quality.PARTIAL) or v.content is None:
            skip(Action.SKIP_NO_CONTENT, f"no bytes ({v.quality.value} version)", t)
            continue
        if partial and in_place:
            skip(Action.SKIP_PARTIAL_IN_PLACE, "partial rebuilds only go to a restore folder", t)
            continue
        if partial:
            t = t.with_name(t.name + PARTIAL_SUFFIX)
        if not _name_ok(t):
            skip(Action.SKIP_UNSAFE, "file name too long", t)
            continue
        pending.append((len(items), v, t, partial))
        items.append(None)

    # collisions: directories win; later files with a clashing key get .unrm-dupN
    dir_keys = set()
    for _, _, t, _ in pending:
        for anc in t.parents:
            if anc == root or not _inside(str(anc), str(root)):
                break
            dir_keys.add(_key(anc))
    used: set[str] = set()
    for idx, v, t, partial in pending:
        target, n = t, 0
        while _key(target) in used or _key(target) in dir_keys or (n and os.path.lexists(target)):
            n += 1
            target = t.with_name(f"{t.name}.unrm-dup{n}")
        if n and (in_place or not _name_ok(target)):
            # shortcut: in place we never invent new names next to user files; skip instead
            items[idx] = PlannedWrite(v, t, Action.SKIP_UNSAFE, partial, "name collision")
            continue
        used.add(_key(target))
        reason = f"name collision; renamed with .unrm-dup{n}" if n else None
        if not os.path.lexists(target):
            items[idx] = PlannedWrite(v, target, Action.CREATE, partial, reason)
            continue
        st = os.lstat(target)
        if not stat.S_ISREG(st.st_mode) or _is_link(st):
            items[idx] = PlannedWrite(
                v, target, Action.SKIP_EXISTS, partial, "exists and is not a regular file"
            )
        elif force:
            items[idx] = PlannedWrite(v, target, Action.OVERWRITE, partial, reason)
        else:
            items[idx] = PlannedWrite(
                v, target, Action.SKIP_EXISTS, partial, "exists; --force to overwrite"
            )
    final = [i for i in items if i is not None]
    root_id = None
    # a fresh root is created by our own mkdir (it fails if the name is taken), so an id read
    # here could only belong to someone else's folder made since the free-name check (RT-35)
    if not fresh:
        with contextlib.suppress(OSError):
            st = os.stat(root) if in_place else os.lstat(root)
            if stat.S_ISDIR(st.st_mode):
                root_id = (st.st_dev, st.st_ino)
    anchor = None
    if not in_place and not fresh and root_id is None:
        anchor = _anchor(root)
    return RestorePlan(
        root,
        in_place,
        final,
        fresh=fresh,
        claude_dir=claude_dir,
        root_id=root_id,
        anchor=anchor,
        stamp=now if fresh else None,
    )


def _anchor(root: Path) -> tuple[Path, tuple[int, int]] | None:
    """Nearest existing ancestor of a missing root (followed: the user chose that path)."""
    p = root.parent
    while not os.path.lexists(p) and p != p.parent:
        p = p.parent
    try:
        st = os.stat(p)
    except OSError:
        return None
    return (p, (st.st_dev, st.st_ino)) if stat.S_ISDIR(st.st_mode) else None


def skip_partials(items: list[PlannedWrite]) -> list[PlannedWrite]:
    """Default policy (CLI without --yes-partial, TUI until confirmed): don't write partials."""
    return [
        replace(i, action=Action.SKIP_PARTIAL, reason="partial rebuild; not written by default")
        if i.partial and i.action in WRITES
        else i
        for i in items
    ]


# --- rendering ---------------------------------------------------------------


def render_partial(v: Version) -> bytes:
    """Known lines in place, each unknown gap replaced by one marker line.

    Assumes PARTIAL content holds the known lines only, concatenated in known_lines order.
    """
    data = v.content or b""
    lines = data.splitlines(keepends=True)
    ranges = sorted(v.known_lines)
    if not ranges or sum(b - a + 1 for a, b in ranges) != len(lines):
        return "⟪unrm: partial rebuild; line positions unknown⟫\n".encode() + data
    out: list[bytes] = []
    nxt, pos = 1, 0
    for a, b in ranges:
        if a > nxt:
            out.append(f"⟪unrm: lines {nxt}–{a - 1} unknown⟫\n".encode())
        n = b - a + 1
        chunk = lines[pos : pos + n]
        if chunk and not chunk[-1].endswith((b"\n", b"\r")):
            chunk[-1] += b"\n"  # keep the marker on its own line
        out.extend(chunk)
        pos += n
        nxt = b + 1
    return b"".join(out)


# --- writing -----------------------------------------------------------------


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view) :]
    os.fsync(fd)


def _walk_dir_fd(root_fd: int, names: tuple[str, ...], stop: tuple[int, int] | None = None) -> int:
    """Open (creating as needed) root/names... without following any symlink below root.

    Refuses to enter the dir whose (st_dev, st_ino) is stop, before any mkdir inside it: the
    root is already proven outside it by _open_root, so a downward walk can only reach that
    subtree through the dir itself."""
    fd = os.dup(root_fd)
    try:
        for name in names:
            with contextlib.suppress(FileExistsError):
                os.mkdir(name, 0o777, dir_fd=fd)
            nfd = os.open(name, os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW | _O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = nfd
            if stop is not None:
                st = os.fstat(fd)
                if (st.st_dev, st.st_ino) == stop:
                    raise OSError(_IN_CLAUDE)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _walk_lstat(root: Path, names: tuple[str, ...], stop: tuple[int, int] | None = None) -> str:
    cur = str(root)
    for name in names:
        cur = os.path.join(cur, name)
        with contextlib.suppress(FileExistsError):
            os.mkdir(cur)
        st = os.lstat(cur)
        if _is_link(st) or not stat.S_ISDIR(st.st_mode):
            raise OSError(f"refusing to follow non-directory {name!r}")
        if (st.st_dev, st.st_ino) == stop:
            raise OSError(_IN_CLAUDE)
    return cur


def _at(parent: int | str, n: str) -> str:
    return n if isinstance(parent, int) else os.path.join(parent, n)


def _write_tmp(parent: int | str, data: bytes) -> str:
    """Create a same-folder .unrm-tmp-<hex> (O_EXCL), write + fsync it; unlink it on any error."""
    dfd = parent if isinstance(parent, int) else None
    tmp = f".unrm-tmp-{secrets.token_hex(6)}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_CLOEXEC | _O_BINARY
    fd = os.open(_at(parent, tmp), flags, 0o666, dir_fd=dfd)
    try:
        try:
            _write_all(fd, data)
        finally:
            os.close(fd)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(_at(parent, tmp), dir_fd=dfd)
        raise
    return tmp


def _write_new(parent: int | str, name: str, data: bytes) -> None:
    """Publish a complete temp file under name without ever replacing an existing entry."""
    dfd = parent if isinstance(parent, int) else None
    tmp = _write_tmp(parent, data)
    try:
        if os.name == "nt":
            os.rename(_at(parent, tmp), _at(parent, name))  # refuses an existing dst
            return
        try:
            os.link(_at(parent, tmp), _at(parent, name), src_dir_fd=dfd, dst_dir_fd=dfd)
        except FileExistsError:
            raise
        except OSError:  # no hard links (exFAT/FAT)
            try:
                os.lstat(_at(parent, name), dir_fd=dfd)
            except FileNotFoundError:
                # shortcut: race, an entry made at name between lstat and rename is replaced;
                # use renameat2 RENAME_NOREPLACE once the stdlib exposes it
                os.rename(_at(parent, tmp), _at(parent, name), src_dir_fd=dfd, dst_dir_fd=dfd)
            else:
                raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST)) from None
    finally:
        with contextlib.suppress(OSError):
            os.unlink(_at(parent, tmp), dir_fd=dfd)


def _overwrite(parent: int | str, name: str, data: bytes, ts: str) -> None:
    """Hard-link backup, then temp file + atomic replace keeping the mode."""
    dfd = parent if isinstance(parent, int) else None

    def at(n: str) -> str:
        return _at(parent, n)

    st = os.stat(at(name), dir_fd=dfd, follow_symlinks=False)
    if not stat.S_ISREG(st.st_mode) or _is_link(st):
        raise OSError(f"refusing to overwrite non-regular file {name!r}")
    bak = f"{name}.unrm-bak-{ts}"
    # fails if the backup name exists: no silent backup replacement
    try:
        os.link(at(name), at(bak), src_dir_fd=dfd, dst_dir_fd=dfd)
    except OSError as e:
        # what link returns on exFAT/FAT (EPERM on Linux, ENOTSUP on macOS) or across mounts (EXDEV)
        if e.errno not in (errno.EPERM, errno.ENOTSUP, errno.EXDEV):
            raise
        raise OSError(
            f"can't keep a backup ({e.strerror}): this filesystem has no hard links "
            "(e.g. exFAT/FAT); restore with --to <folder on another disk> instead"
        ) from e
    try:
        tmp = _write_tmp(parent, data)
        try:
            os.chmod(at(tmp), stat.S_IMODE(st.st_mode), dir_fd=dfd)
            os.replace(at(tmp), at(name), src_dir_fd=dfd, dst_dir_fd=dfd)
        except BaseException:
            os.unlink(at(tmp), dir_fd=dfd)
            raise
    except BaseException as e:
        # the replace did not happen: the backup is only a second name for the original
        note = _drop_twin_backup(parent, name, bak, st)
        if note and isinstance(e, OSError):
            raise OSError(e.errno, f"{e.strerror or e}; {note}") from e
        raise


def _drop_twin_backup(parent: int | str, name: str, bak: str, orig: os.stat_result) -> str | None:
    """Unlink bak only while it is a second name for the untouched original; keep it otherwise.

    The backup is opened first and the fd held across the unlink, so if the target turns out to
    have been replaced meanwhile, the original bytes are written back under bak from the fd.
    Any OSError before the unlink leaves the backup as it is. Returns a note for the error
    message when the backup had to be re-created (or could not be)."""
    dfd = parent if isinstance(parent, int) else None
    flags = os.O_RDONLY | _O_NOFOLLOW | _O_CLOEXEC | _O_BINARY
    want = (orig.st_dev, orig.st_ino)

    def same(n: str) -> bool:
        s = os.stat(_at(parent, n), dir_fd=dfd, follow_symlinks=False)
        return (s.st_dev, s.st_ino) == want

    try:
        fd = os.open(_at(parent, bak), flags, dir_fd=dfd)
    except OSError:
        return None
    try:
        held = os.fstat(fd)
        if (held.st_dev, held.st_ino) != want or not (same(bak) and same(name)):
            return None  # not (or no longer) a twin of the original: it may be the only copy
        os.unlink(_at(parent, bak), dir_fd=dfd)
        with contextlib.suppress(OSError):  # target missing or unreadable: treat as changed
            if same(name):
                return None
        try:
            with os.fdopen(os.dup(fd), "rb") as src:
                _write_new(parent, bak, src.read())
        except OSError:
            return f"the original was replaced meanwhile and {bak} could not be re-created"
        return f"the original was replaced meanwhile, so it is kept as {bak}"
    except OSError:
        return None
    finally:
        os.close(fd)


_IN_CLAUDE = "it is inside the claude dir"


def _refuse_in_claude(fd: int | None, path: Path, claude_dir: Path | None) -> None:
    """Raise if the opened dir is at/under claude_dir: by (st_dev, st_ino) walking '..' up
    from fd, so no symlink or rename can hide it; by real path where there is no fd."""
    if claude_dir is None:
        return
    if _at_or_under(path, claude_dir):
        raise OSError(_IN_CLAUDE)
    if fd is None:
        return
    try:
        cst = os.stat(claude_dir)
    except OSError:
        return  # nothing there to protect
    top = (cst.st_dev, cst.st_ino)
    cur = os.dup(fd)
    try:
        st = os.fstat(cur)
        while (st.st_dev, st.st_ino) != top:
            nxt = os.open("..", os.O_RDONLY | _O_DIRECTORY | _O_CLOEXEC, dir_fd=cur)
            os.close(cur)
            cur = nxt
            up = os.fstat(cur)
            if (up.st_dev, up.st_ino) == (st.st_dev, st.st_ino):
                return  # reached /
            st = up
    except PermissionError:
        return  # shortcut: unreadable ancestor; the real-path check above still ran
    finally:
        os.close(cur)
    raise OSError(_IN_CLAUDE)


def _open_missing_to(plan: RestorePlan) -> int | None:
    """Create a --to root that was missing at plan time: open the planned ancestor, check it
    is the same dir and not in the claude dir, then create the rest without following links."""
    if plan.anchor is None:
        raise OSError("no existing parent folder")
    anchor, anchor_id = plan.anchor
    names = plan.root.relative_to(anchor).parts
    if not _HAS_DIR_FD:
        st = os.stat(anchor)
        if (st.st_dev, st.st_ino) != anchor_id:
            raise OSError("parent folder changed since planning")
        _refuse_in_claude(None, anchor, plan.claude_dir)
        _walk_lstat(anchor, names)
        return None
    afd = os.open(anchor, os.O_RDONLY | _O_DIRECTORY | _O_CLOEXEC)
    try:
        st = os.fstat(afd)
        if (st.st_dev, st.st_ino) != anchor_id:
            raise OSError("parent folder changed since planning")
        _refuse_in_claude(afd, anchor, plan.claude_dir)
        return _walk_dir_fd(afd, names)
    finally:
        os.close(afd)


def _open_root(plan: RestorePlan) -> int | None:
    """Create/open the root once. Its last component is never followed as a symlink
    (except a --project folder in place), and it must still be the directory planned."""
    fd = _open_root_unchecked(plan)
    try:
        _refuse_in_claude(fd, plan.root, plan.claude_dir)
    except BaseException:
        if fd is not None:
            os.close(fd)
        raise
    return fd


def _rebase(plan: RestorePlan, root: Path) -> None:
    """Move the plan to a new root: targets under the old root keep their checked relative part."""
    old = plan.root
    plan.items = [
        replace(i, target=root / i.target.relative_to(old)) if i.target.is_relative_to(old) else i
        for i in plan.items
    ]
    plan.root = root


def _open_root_or_next(plan: RestorePlan) -> int | None:
    """_open_root; a fresh root that exists by now moves on to <stamp>-2..-99 (RT-35)."""
    for n in range(2, 100):
        try:
            return _open_root(plan)
        except FileExistsError:
            # a regular file named unrm-restored must fail once and keep its root, not walk to -99
            if not (plan.fresh and plan.stamp is not None and os.path.isdir(plan.root.parent)):
                raise
            _rebase(plan, plan.root.with_name(f"{plan.stamp}-{n}"))
    return _open_root(plan)


def _open_root_unchecked(plan: RestorePlan) -> int | None:
    root = plan.root
    if plan.fresh:
        os.makedirs(root.parent, exist_ok=True)
        if _is_link(os.lstat(root.parent)):
            raise OSError(f"{root.parent.name} is a symlink")
        os.mkdir(root)  # fails if it exists
    elif plan.in_place:
        if not os.path.isdir(root):
            raise FileNotFoundError(f"--project folder not found: {root}")
    elif plan.root_id is None:
        fd = _open_missing_to(plan)
        if fd is not None or _HAS_DIR_FD:
            return fd
        st = os.lstat(root)
        if _is_link(st) or not stat.S_ISDIR(st.st_mode):
            raise OSError("output folder is not a plain directory")
        return None
    if _HAS_DIR_FD:
        flags = os.O_RDONLY | _O_DIRECTORY | _O_CLOEXEC | (0 if plan.in_place else _O_NOFOLLOW)
        fd = os.open(root, flags)
        st = os.fstat(fd)
    else:
        fd = None
        st = os.stat(root) if plan.in_place else os.lstat(root)
        if _is_link(st) or not stat.S_ISDIR(st.st_mode):
            raise OSError("output folder is not a plain directory")
    if plan.root_id is not None and (st.st_dev, st.st_ino) != plan.root_id:
        if fd is not None:
            os.close(fd)
        raise OSError("output folder changed since planning")
    return fd


def _write_one(
    root: Path,
    root_fd: int | None,
    item: PlannedWrite,
    data: bytes,
    ts: str,
    claude_id: tuple[int, int] | None,
) -> None:
    *dirs, name = item.target.relative_to(root).parts
    if root_fd is not None:
        fd = _walk_dir_fd(root_fd, tuple(dirs), claude_id)
        try:
            if item.action == Action.OVERWRITE:
                _overwrite(fd, name, data, ts)
            else:
                _write_new(fd, name, data)
        finally:
            os.close(fd)
    else:
        parent = _walk_lstat(root, tuple(dirs), claude_id)
        if item.action == Action.OVERWRITE:
            _overwrite(parent, name, data, ts)
        else:
            _write_new(parent, name, data)


def apply_plan(plan: RestorePlan, *, confirm: Callable[[PlannedWrite], bool]) -> list[PlannedWrite]:
    """Write via a dir_fd walk; creates use a temp file published without replacing (link/rename)

    Returns every item, with .error set on failures. Overwrites keep a hard-linked
    "<name>.unrm-bak-<ts>" first and replace atomically, preserving the file mode.
    A fresh root that exists by apply time moves on to <stamp>-2..-99; plan.root and the item
    targets are updated in place, so callers must read plan.root after apply.
    """
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    root_error: str | None = None
    root_fd: int | None = None
    if any(i.action in WRITES for i in plan.items):
        try:
            root_fd = _open_root_or_next(plan)
        except OSError as e:
            root_error = f"output folder: {e.strerror or e}"
    try:
        return _apply_items(plan, confirm, ts, root_fd, root_error)
    finally:
        if root_fd is not None:
            os.close(root_fd)


def _apply_items(
    plan: RestorePlan,
    confirm: Callable[[PlannedWrite], bool],
    ts: str,
    root_fd: int | None,
    root_error: str | None,
) -> list[PlannedWrite]:
    root = plan.root
    out: list[PlannedWrite] = []
    claude_id: tuple[int, int] | None = None
    if plan.claude_dir is not None:
        with contextlib.suppress(OSError):  # a missing claude dir needs no protection
            cst = os.stat(plan.claude_dir)
            claude_id = (cst.st_dev, cst.st_ino)
    for item in plan.items:
        if item.action not in WRITES:
            out.append(item)
            continue
        if root_error:
            out.append(replace(item, error=root_error))
            continue
        if not _inside(os.path.abspath(item.target), os.path.abspath(root)) or (
            plan.claude_dir is not None and _at_or_under(item.target, plan.claude_dir)
        ):
            out.append(replace(item, action=Action.SKIP_UNSAFE, reason="target left the root"))
            continue
        if item.action == Action.OVERWRITE and not confirm(item):
            out.append(replace(item, action=Action.SKIP_EXISTS, reason="overwrite declined"))
            continue
        data = item.version.content
        if data is None:
            out.append(replace(item, action=Action.SKIP_NO_CONTENT, reason="no bytes"))
            continue
        if item.partial:
            data = render_partial(item.version)
        try:
            _write_one(root, root_fd, item, data, ts, claude_id)
        except OSError as e:
            out.append(replace(item, error=f"{type(e).__name__}: {e.strerror or e}"))
        else:
            out.append(item)
    return out
