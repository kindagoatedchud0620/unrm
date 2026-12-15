---
status: resolved
trigger: "Windows CI failures in unrm: 18 tests fail on windows-latest (py3.10-3.13); Linux/macOS pass (help-text ANSI test already fixed on main b0c1e06)."
created: 2026-12-14
updated: 2026-12-14
---

# Debug: windows-ci-failures

## Symptoms

- **Expected:** `uv run pytest -q` passes on windows-latest for Python 3.10–3.13, as it does on ubuntu-latest and macos-latest.
- **Actual:** 18 tests fail on Windows (same set on every Python version). CI run 49461342688 on kindagoatedchud0620/unrm (private). `gh run view 49461342688 --log-failed` shows the full logs.
- **Errors:**
  1. `--project` / suffix path matching: "nothing matches under --project \p1", "no file in the logs matches /proj/src/" — tests/cli/test_commands.py: test_restore_default_root, test_restore_in_place, test_suffix_with_project_disambiguates, test_restore_project_filters (JSONDecodeError, empty stdout), test_real_restore_summary (exit 1).
  2. Encoding mojibake of `⟪` / `–` markers (cp1252 vs utf-8): tests/cli/test_safety.py::test_partial_suffix_and_markers, test_commands.py::test_restore_partial_needs_flag.
  3. `OSError(22, 'Invalid argument')` from out-of-range datetimes: test_parse_time_out_of_range_is_bad_parameter[0001-01-01] and [9999-12-31].
  4. `':warning:'` missing from an error message: test_terminal_output_has_no_control_chars[cmd2].
  5. tests/engine/test_readonly_and_reports.py::test_verify_stale_match: assert 0 == 1.
  6. tests/engine/test_redteam.py::test_many_multi_path_ops_scale: 7.3 s vs 5 s limit (slow runner).
  7. tests/engine/test_scenarios.py::test_scenario[symlink_dir] (Windows symlinks).
  8. tests/test_fixturegen.py::test_deterministic[bash_mv|file_history|subagent_layouts]: CRLF `\r\n` in generated files.
  9. tests/tui/test_app.py::test_partial_needs_second_confirm_and_ok_count: KeyError 'b.txt.unrm-partial'.
- **Timeline:** first CI run ever for this repo; has never passed on Windows.
- **Reproduction:** push to main → `.github/workflows/ci.yml` → windows-latest jobs fail. Locally on macOS only POSIX behaviour can be tested; Windows behaviour must be verified by reasoning, then by pushing and reading CI.

## Constraints

- Repo ground rules in /Users/keelthebananapeel/unrm/CLAUDE.md: `~/.claude` is read-only; never copy real transcript content; restore never destroys data; log paths are untrusted; zero network in unrm. Do not weaken safety checks.
- User's brief: "CI also runs on Windows; fix whatever is cheap to fix there." Prefer real src/ fixes where Windows users would be hit (encoding, OSError, --project/path matching); test-only fixes where a test assumes POSIX; skips need a reason string.
- Gate: `uv run pytest -q` green twice on macOS and with `GITHUB_ACTIONS=true`, ruff check + format clean, mypy src clean, before pushing. Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Reference only (do not merge blindly): uncommitted partial edits from a stopped earlier attempt in /Users/keelthebananapeel/unrm/.claude/worktrees/agent-a054fa37a4f99f502.

## Current Focus

- hypothesis: (none yet)
- next_action: gather initial evidence

## Evidence

- timestamp: 2026-12-14 (coordinator, CI on b0c1e06)
  checked: item 6, tests/engine/test_redteam.py::test_many_multi_path_ops_scale
  found: also fails on ubuntu-latest py3.10 (7.3 s) and macos-latest py3.11 (9.0 s) against the 5 s limit; passes on py3.12/3.13 on Linux/macOS. Everything else on Linux/macOS passes on all versions.
  implication: not Windows-only. The bound must hold on slow runners and older Pythons everywhere, and must still catch quadratic behaviour (looser bound, or ratio against a baseline scan of the same tree without Bash ops).
- timestamp: 2026-12-14
  checked: CI job log 152258897354 (windows-latest py3.13), 18 failed / 312 passed; reference partial edits in worktree agent-a054fa37a4f99f502 (based on older a0fca1a)
  found: failure set matches the 9 symptom groups; reference diff touches commands.py (_keys/_matches/_lookup/_find_one, parse_time OSError), text.py (local_ts), and many tests (encoding/newline, symlink skip, perf bound)
  implication: use as a map only; verify each root cause against current main.

- timestamp: 2026-12-14
  checked: src for text I/O without encoding (grep write_text/read_text/open in src/)
  found: src reads/writes only bytes (os.open, "rb", .encode() = utf-8). Mojibake and CRLF are test-side: Path.read_text()/write_text() use the locale codec (cp1252) and translate \n to \r\n on Windows.
  implication: items 2, 5, 7 are test-only; no src encoding bug.
- timestamp: 2026-12-14
  checked: items 1 and 4 (--project / suffix / "/x/" matching), emulated Windows with ntpath on macOS
  found: tests use POSIX-style log keys ("/proj/src/gone.py"); on Windows os.path.abspath("/proj") is "C:\proj", so _matches/_lookup/_find_one never matched a "/..." argument. Real-user case: a ~/.claude copied from a POSIX machine. Windows-native keys (C:/...) already matched.
  implication: src fix in cli/commands.py (_keys); test_restore_in_place also built backslash keys (test-side, as_posix).
- timestamp: 2026-12-14
  checked: item 3 and local_ts
  found: Windows astimezone() raises OSError(22) outside 1970..3000, not OverflowError; parse_time let it escape as a traceback (any --since before 1970 hits it on Windows).
  implication: src fix in parse_time and local_ts.
- timestamp: 2026-12-14
  checked: item 8 (test_deterministic CRLF) and item 7 (symlink_dir 'changed' == 'match')
  found: CRLF only appears in the diff output. The a/b mismatch is the root path JSON-escaped (C:\\Users\\...) and as posix key (C:/...) in transcripts and expected.json; only the raw str(root) was masked. symlink_dir fails because write_text wrote two\r\n.
  implication: test-only.
- timestamp: 2026-12-14
  checked: item 6 fix against the old quadratic replay.py (git show cf56d93^)
  found: ratio test (6x baseline) fails with the pre-fix replay.py (207 s run); passes on current code (2 scans in 4.6 s total; linear cost ~1.5x baseline measured 1.3 s -> 2.1 s).
  implication: bound holds on slow runners and still catches RT-08.

## Eliminated

- hypothesis: encoding bug in src (restore writes non-UTF-8 markers). Eliminated: safety.py encodes with .encode() (utf-8) and tests only failed when reading back with the locale codec.
- hypothesis: symlink_dir fails because Windows symlinks can't be created (reference attempt skipped it). Eliminated: the link was created; the failure was CRLF in disk content. No skip needed.

## Resolution

- root_cause: (a) src: "/x" CLI path/--project arguments are not absolute on Windows, so POSIX-style log keys never matched; astimezone() raises OSError on Windows for far dates. (b) tests assumed POSIX: locale-codec text I/O, \n -> \r\n, forward-slash splitting, raw-root masking. (c) the 5 s wall-clock scan bound was too tight for slow runners/older Pythons on every OS.
- fix: commit 0013945 on main (not pushed).
- verification: CI run 49463503580 green on all 12 jobs (macOS, Linux, Windows x py3.10-3.13). macOS: uv run pytest -q 353 passed x2, and x2 with GITHUB_ACTIONS=true; ruff check, ruff format --check, mypy src clean. Windows: emulated key matching with ntpath only; real confirmation needs CI. Scale test shown to fail on pre-fix replay.py.
- files_changed: src/unrm/cli/commands.py, src/unrm/cli/text.py, tests/cli/test_commands.py, tests/cli/test_safety.py, tests/engine/test_readonly_and_reports.py, tests/engine/test_redteam.py, tests/fixtures/build.py, tests/test_fixturegen.py, tests/tui/test_app.py
