"""Restore safety layer (frozen API; implemented by cli-builder). The TUI restores only via this.

Rules (CLAUDE.md §4-5): never destroy data; default output is a fresh ./unrm-restored/<ts>/;
--in-place only creates missing files; overwrite needs force + interactive confirm;
every log path is untrusted and must land inside the chosen root.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from unrm.engine.api import Version


class Action(str, Enum):
    CREATE = "create"
    OVERWRITE = "overwrite"  # only with force=True and confirm() returning True
    SKIP_EXISTS = "skip: exists"
    SKIP_UNSAFE = "skip: unsafe path"
    SKIP_NO_CONTENT = "skip: nothing rebuildable"
    SKIP_PARTIAL_IN_PLACE = "skip: partial rebuild not written in place"
    SKIP_CLAUDE_DIR = "skip: target inside claude dir"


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
    """
    raise NotImplementedError


def apply_plan(plan: RestorePlan, *, confirm: Callable[[PlannedWrite], bool]) -> list[PlannedWrite]:
    """Write files via a dir_fd walk (O_EXCL, O_NOFOLLOW where available).

    Returns every item, with .error set on failures. Overwrites keep a hard-linked
    "<name>.unrm-bak-<ts>" first and replace atomically, preserving the file mode.
    """
    raise NotImplementedError


def safe_target(root: Path, original_path: str) -> Path | None:
    """Map an untrusted log path to a path inside root, or None if it can't be made safe."""
    raise NotImplementedError
