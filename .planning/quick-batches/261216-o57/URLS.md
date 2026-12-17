# Looked-up sources (coordinator, web search on code.claude.com, 2026-12-16)

- cleanupPeriodDays: https://code.claude.com/docs/en/settings-reference
  (all settings; cleanupPeriodDays defaults to 30 days, must be >= 1; sessions older than it are swept)
- /rewind and checkpointing: https://code.claude.com/docs/en/checkpointing
  (/rewind restores Claude's file-tool edits; changes made by Bash commands are not tracked the same way)
- Related: https://code.claude.com/docs/en/claude-directory (what lives under ~/.claude)

# Measured numbers from window A (real logs, counts only, 2026-12-16)
- B6 stale rate: replace <RATE> with "71%" (1089 of 1534 exact versions are stale; 547 of them are `match (stale)`, i.e. still equal to the disk).
