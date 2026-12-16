# Launch drafts (NOT posted)

Drafts only. Numbers measured 2026-12-11 (575 checked, 99.5% exact, 99.6% full-source, list 1.8 s). Re-measure and re-check every claim against the README before posting.

## Show HN

**Title:** Show HN: unrm – recover files Claude Code deleted with rm, from its local logs

**Text:**

Claude Code's [/rewind](https://code.claude.com/docs/en/checkpointing) rolls back files Claude changed with its file editing tools, from that session's checkpoints; a file that only Bash commands changed (`rm -rf`, `mv`, `sed -i`, `>`) stays as it is. Claude Code also already keeps a lot under ~/.claude: full session transcripts with every Write, Edit and Read, plus file-history backups.

unrm reads those logs (read-only, no network) and replays each file's history. That includes deletions and renames done through Bash, so you can see what's gone and get it back:

    unrm missing                       # what's gone, and which command removed it
    unrm show src/app.py               # one file's timeline
    unrm restore --dry-run src/        # preview
    unrm restore src/                  # writes into ./unrm-restored/<time>/

It labels every result honestly. "Exact" means every byte is known. "Partial" means only some lines are known, from ranged Reads, and partial files are written only on request with a `.unrm-partial` suffix. "Unknown" or "stale" means something unrm can't replay (a script, a formatter, `git pull`) changed the file later. By default it never overwrites anything.

On my own ~30 days of logs, `unrm verify` checked 575 files that are still on disk. The rebuild matched the current file byte for byte for 99.5% of them (99.6% for full-content sources). That's one machine, not a guarantee. `unrm verify` measures it on yours.

Limits: it only knows files Claude touched, and only while the logs exist. Claude Code deletes sessions after `cleanupPeriodDays` (default 30), so raise that setting if you want a longer safety net.

Install (not on PyPI yet): from a clone, `uv tool install .` or `pipx install .`. MIT licensed.

## X / Bluesky

Get back text files Claude Code wrote, edited or read in full, even after `rm`, for as long as its logs still exist.

It rebuilds files from Claude Code's own local logs, read-only and with no network. On one dev's ~30 days of logs, 99.5% of checked files rebuilt byte-for-byte.

Not on PyPI yet. From a clone: uv tool install .

## Reddit r/ClaudeAI

**Title:** I built unrm: get back files Claude Code deleted with `rm`, from its logs

**Body:**

If Claude Code has ever run `rm -rf` on something you needed, or clobbered a file with `sed -i` or `>`, /rewind may not help: it only tracks files Claude edited with its own tools, and a file that only Bash changed stays as it is ([checkpointing docs](https://code.claude.com/docs/en/checkpointing)).

Claude Code's local logs in ~/.claude usually still hold that content. unrm reads them (strictly read-only, no network, no telemetry) and rebuilds files:

- `unrm missing` lists the files that are gone and the command that removed them
- `unrm show <file>` shows one file's timeline with diffs
- `unrm restore --dry-run <path>`, then `unrm restore <path>`, writes into a fresh `./unrm-restored/<time>/` folder, never over your files
- `unrm verify` checks how accurate its rebuilds are on your own machine
- bare `unrm` opens a TUI

What it can't do:
- recover files Claude never wrote, edited or read
- recover anything after Claude Code deletes old sessions (`cleanupPeriodDays`, default 30; you can raise it in ~/.claude/settings.json)
- replay changes made by scripts, formatters or `git pull`. Those files are marked unknown/stale, and unrm restores only the last state it knows exactly.

On my ~30 days of logs: 575 files checked, 99.5% byte-for-byte matches, and `unrm list` took 1.8 s. Your numbers will differ.

Not on PyPI yet. From a clone: `uv tool install .` / `pipx install .`. MIT. Feedback and bug reports welcome. Please don't paste real transcript content into issues.
