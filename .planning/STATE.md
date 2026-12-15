# State

Current: Phase 1 (Safety and data integrity) — closing; Phase 2 (Wrong "exact" labels) next.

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
