"""Find transcripts under a claude dir (design §1.1). Read-only: only listing and stat."""

from __future__ import annotations

import os
from pathlib import Path


def transcripts(claude_dir: Path) -> list[tuple[Path, str]]:
    """(transcript, session_id) for main and subagent transcripts, oldest file first.

    Main: projects/*/<session>.jsonl. Subagents: projects/*/<session>/subagents/**/agent-*.jsonl
    (covers the subagents/workflows/<x>/ layout). journal.jsonl and sidecars are skipped.
    """
    projects = claude_dir / "projects"
    found: list[tuple[Path, str]] = []
    if not projects.is_dir():
        return found
    for proj in projects.iterdir():
        if not proj.is_dir():
            continue
        for f in proj.glob("*.jsonl"):
            if f.name != "journal.jsonl" and f.is_file():
                found.append((f, f.stem))
        for sub in proj.glob("*/subagents"):
            for f in sub.rglob("agent-*.jsonl"):
                if f.is_file():
                    found.append((f, sub.parent.name))

    def key(item: tuple[Path, str]) -> tuple[int, str]:
        try:
            return (os.stat(item[0]).st_mtime_ns, str(item[0]))
        except OSError:
            return (0, str(item[0]))

    # resumed sessions copy history: the oldest file wins the uuid dedupe
    return sorted(found, key=key)
