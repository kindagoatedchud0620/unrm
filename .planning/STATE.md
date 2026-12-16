# State

Current: Phase 4 done; Phase 5 (Docs and claims) next.

### Blockers/Concerns

- Nothing pushed since c28cfc1; Windows-only paths of the Phase 1 fixes are untested until CI runs.

### Quick Tasks Completed

| # | Description | Date | Commit | Directory |
|---|-------------|------|--------|-----------|
| 261215-014 | Atomic restore writes (RT-27) | 2026-12-15 | 70ab5b4 | .planning/quick/261215-014-fix-plan-item-1-atomic-restore-writes-in-src-unrm-cli-safety |
| 261215-015 | Refuse claude-dir aliases per target folder | 2026-12-15 | 58440f6 | .planning/quick/261215-015-fix-plan-item-2-claude-dir-identity-check-per-target-in-plac |
| 261215-016 | Same-second default restore root moves to -N (RT-35) | 2026-12-15 | 5e7b7f2 | .planning/quick/261215-016-fix-plan-item-3-same-second-default-restore-root-two-default |
| 261215-017 | Survive non-UTF-8 stdout; parseable --json (RT-33) | 2026-12-15 | afaab29 | .planning/quick/261215-017-fix-plan-item-4-non-utf-8-stdout-with-stdout-encoding-cp1252 |
| 261215-018 | Linear path regexes (RT-31) | 2026-12-15 | dd4ba23 | .planning/quick/261215-018-fix-plan-item-5-quadratic-path-regexes-one-long-token-withou |
| 261215-d9x | cp/mv no-clobber flags leave target unknown (fix-plan 6) | 2026-12-15 | 5c56162 | .planning/quick/261215-d9x-fix-plan-item-6-cp-mv-no-clobber-flags-src-unrm-engine-bash |
| 261215-d9y | Follow cd/pushd/popd and subshells in one command (RT-28) | 2026-12-15 | 7275800 | .planning/quick/261215-d9y-fix-plan-item-7-cwd-changes-inside-one-command-cd-sub-cat-a |
| 261215-d9z | Clock-skew check keyed per transcript (RT-29) | 2026-12-15 | 1d8f3a6 | .planning/quick/261215-d9z-fix-plan-item-8-subagent-clock-skew-the-rt-09-clock-skew-che |
| 261215-da0 | Scripts soft-taint the cwd tree, incl. subshells (fix-plan 9) | 2026-12-15 | 7278368 | .planning/quick/261215-da0-fix-plan-item-9-scripts-that-write-files-without-naming-them |
| 261215-da1 | Lossy U+FFFD reads are unknown (fix-plan 10) | 2026-12-15 | 8b0b8e1 | .planning/quick/261215-da1-fix-plan-item-10-lossy-reads-a-read-whose-content-contains-u |
| 261215-da2 | Bare git clean taints the cwd tree (fix-plan 11) | 2026-12-15 | 5f78a8a | .planning/quick/261215-da2-fix-plan-item-11-git-clean-bare-git-clean-fd-and-fdx-ffdx-xd |
| 261215-jq7 | Memory no longer grows with edits x file size (fix-plan 12) | 2026-12-15 | 4243daa | .planning/quick/261215-jq7-fix-plan-item-12-memory-edits-x-file-size |
| 261215-jq8 | q stops the TUI scan inside a big transcript (fix-plan 13) | 2026-12-15 | 6cde00b | .planning/quick/261215-jq8-fix-plan-item-13-tui-quit-hangs-during-scan |
| 261215-vtv | Match user paths like log paths; --glob names, **/ and folder suffixes (fix-plan 15-16) | 2026-12-15 | 4cf416e | .planning/quick/261215-vtv-fix-plan-items-15-16-finding-files |
| 261215-vtw | Disk equal to best is match, even when stale (fix-plan 17) | 2026-12-15 | ff9e263 | .planning/quick/261215-vtw-fix-plan-item-17-disk-equals-best-is-match |
| 261215-vtx | Short commands, --restorable, show moved to (fix-plan 18-20) | 2026-12-15 | fe0f230 | .planning/quick/261215-vtx-fix-plan-items-18-20-list-missing-show-output |
| 261215-vty | JSON errors on stdout, --version, clearer restore messages (fix-plan 21-23) | 2026-12-15 | f0ca095 | .planning/quick/261215-vty-fix-plan-items-21-23-json-errors-version-messages |
