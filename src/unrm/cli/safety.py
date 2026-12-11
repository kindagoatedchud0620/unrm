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


@dataclass(frozen=True)
class PlannedWrite:
    version: Version
    target: Path  # absolute destination
    action: Action
    partial: bool  # True -> target name gets ".unrm-partial" suffix
    reason: str | None = None


@dataclass
class RestorePlan:
    root: Path
    in_place: bool
    items: list[PlannedWrite]


def plan_restore(
    versions: list[Version],
    *,
    to: Path | None = None,
    in_place: bool = False,
    in_place_root: Path | None = None,
    force: bool = False,
    now: str | None = None,
) -> RestorePlan:
    """Pure: decide every target and action. Touches the filesystem only to stat()."""
    raise NotImplementedError


def apply_plan(plan: RestorePlan, *, confirm: Callable[[PlannedWrite], bool]) -> list[PlannedWrite]:
    """Write files (O_CREAT|O_EXCL, no symlink following). Returns what was actually written."""
    raise NotImplementedError


def safe_target(root: Path, original_path: str) -> Path | None:
    """Map an untrusted log path to a path inside root, or None if it can't be made safe."""
    raise NotImplementedError
