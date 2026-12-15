# Roadmap: unrm v0.1 hardening

Source: docs/review/fix-plan.md (round-4 review, all recommendations approved 2026-12-14).
Each item: failing test first (synthetic fixtures only), smallest fix, one atomic commit,
full pytest + ruff + mypy green. Ground rules in CLAUDE.md apply to every task.

## Phase 1: Safety and data integrity
**Goal:** a restore can never leave a file that looks complete but isn't, never write into the claude dir, and never crash or stall on hostile input.
Items 1-5: atomic writes; claude-dir identity check per target; same-second fresh-root retry; non-UTF-8 stdout; linear-time path regexes.

## Phase 2: Wrong "exact" labels
**Goal:** no rebuild is labeled exact unless the logs prove it.
Items 6-11: cp/mv no-clobber flags; cd/pushd/subshell cwd within one command; subagent clock skew keyed per transcript; scripts taint the cwd tree; lossy U+FFFD reads; git clean.

## Phase 3: Scale
**Goal:** memory stays bounded on large, often-edited files; the TUI quits instantly.
Items 12-13 (14 deferred: no cache).

## Phase 4: Finding files and output
**Goal:** what users type matches what the logs hold, and output is short, scriptable and honest.
Items 15-23: canonical user paths; glob and folder matching; match vs changed; short commands; --restorable; moved-to; JSON errors; --version; messages and help width.

## Phase 5: Docs and claims
**Goal:** every README and launch claim is measured and matches the code.
Items 24-27 (after phases 1-4; re-measure on real logs read-only, redacted counts only).

## Phase 6: CI
**Goal:** CI covers Python 3.14 and the lowest allowed dependency versions.
Item 28.
