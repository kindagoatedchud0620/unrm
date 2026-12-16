---
phase: quick-261215-vtv
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - tests/cli/test_finding.py
  - tests/cli/test_commands.py
  - src/unrm/cli/safety.py
  - src/unrm/cli/commands.py
autonomous: true
requirements:
  - fix-plan-15
  - fix-plan-16

estimate:
  tokens: 75000
  raw_tokens: 75000
  tasks: 3
  confidence: low   # no calibration run (the brief forbids GSD commands), so factor 1.0 and zero samples

must_haves:
  truths:
    - "Shell in a symlinked folder (logs keyed by the logical link path, $PWD = link, os.getcwd() = the physical folder): `restore x`, `restore ./x`, `restore src`, `restore src/`, `restore 'src/*.py'`, `restore x --project .`, `list --project .` and `list --glob ./src` all match the logged files. At HEAD every one of them fails: 'no file in the logs matches', '2 files match x', or 'nothing matches under --project .'"
    - "On macOS, arguments under /private/tmp or /private/var (relative ones from such a cwd, and absolute ones as typed) match the folded /tmp and /var log keys, because every user path form goes through engine paths.canon"
    - "`restore x --in-place --project . --dry-run` from the symlinked folder plans `create` at the physical path (real/x). A $PWD that is not the cwd is ignored: `restore x` stays ambiguous, and `--project .` matches nothing, in place or not"
    - "`list --glob NAME` with no wildcard lists files named NAME and files inside folders named NAME, at any depth. `*/NAME` and `**/NAME` list the same files. `**/` matches zero or more folders (also mid-pattern and in absolute patterns). Absolute and ./-relative patterns stay anchored"
    - "Restore's suffix fallback matches whole path components, for files and folders: `restore proj/src` restores that folder, and `mysrc` never matches `src`. It refuses as ambiguous when the suffix names 2 or more different files or folders"
    - "The no-match hint suggests a `list --glob` that searches wider, and in the test index that command finds files: a bare name gives '*NAME', a multi-part or absolute path gives its last component, a relative glob gives itself, an absolute glob gives its last component"
    - "Windows behaviour is kept: POSIX-style `/p1` and `\\p1` --project keys (commit 0013945) still match (test_suffix_with_project_disambiguates), and drive-letter keys come out of canon as C:/... . Full pytest, ruff check, ruff format --check and mypy src pass. One commit"
  artifacts:
    - path: src/unrm/cli/safety.py
      provides: "user_paths(arg) (abspath, realpath, and $PWD-joined when $PWD is the cwd), _same_dir(a, b), and _in_place_target that also tries canon and logical forms of --project when they are the same folder. plan_restore passes `project or root`"
    - path: src/unrm/cli/commands.py
      provides: "_keys (canon over safety.user_paths plus the arg as typed), _within (group_key compare), _matcher (restore/show), _glob ('**/' = zero or more folders), _suffix_root, _glob_matcher (--glob), _in_project (CLI-side --project for list/missing/show/restore), _lookup returning (records, ambiguous), the new _no_match hint and the new --glob help"
    - path: tests/cli/test_finding.py
      provides: "New file. A real-engine symlinked-folder fixture (items 15) and parametrized fake-engine --glob, suffix and hint tests (item 16). 43 tests"
    - path: tests/cli/test_commands.py
      provides: "test_restore_in_place and test_restore_force_with_tty_confirms put canonical (engine-style) keys in the fake index"
  key_links:
    - from: src/unrm/cli/commands.py
      to: src/unrm/cli/safety.py
      via: "_keys -> safety.user_paths(arg) -> engine paths.canon on each form"
    - from: src/unrm/cli/commands.py
      to: src/unrm/engine/paths.py
      via: "_within / _in_project compare paths.group_key and use paths.under, the same rule the engine used for Filter.project"
    - from: src/unrm/cli/safety.py
      to: src/unrm/engine/paths.py
      via: "plan_restore -> _in_place_target(project or root, v.path) -> canon(user_paths(project)) bases, kept only if _same_dir(base, proj)"
---

<objective>
Fix-plan items 15 and 16 ("finding files"): user path arguments must find the files the logs name.

Root causes, reproduced in planning at HEAD 995e459 on a synthetic tree under the scratchpad (macOS, so the tree sat under /private/tmp):
- (15) `_keys` builds `os.path.abspath(arg)` and never calls `paths.canon`. The engine folds /private/tmp and /private/var to /tmp and /var, but the CLI key keeps /private. `os.getcwd()` returns the physical folder, so a shell in a symlinked folder never produces the logical path the logs use. `--project` has the same problem: `list` passes abspath into the engine filter, and show/restore prefix-match `_keys(project)`. Observed: `restore x` gives '2 files match x' (only the suffix fallback found it). `restore src`, `restore src/`, `restore ./x` and `restore 'src/*.py'` give 'no file in the logs matches'. `list --project .` gives 'no files match'. An absolute `/private/tmp/.../x` gives no match. In-place has a second gap: `_in_place_target` compares canonical log keys (/tmp/...) against the abspath or realpath of --project (/private/tmp/...). Once the CLI matched, it would refuse those files as "outside --project".
- (16) `_matches`: a wildcard-free `--glob` is taken as a cwd-relative path. A glob containing "/" is joined to `os.getcwd()`. fnmatch's `**/` needs 1 or more folders. The suffix fallback (`endswith("/" + arg)`) can never match a folder. The hint is `'*' + last component`, which is wrong for folders (`'*src'`) and for globs (`'**.py'` from `src/*.py`). Observed: `list --glob README.md`, `'*/README.md'`, `'**/README.md'`, `deep/**/README.md` and `--glob src` all list nothing. `/abs/other/**/README.md` misses `/abs/other/README.md`.

Decided semantics (planner's call within the items' wording; each one is pinned by a test):
1. A user path form is any of: abspath, realpath, $PWD joined to a relative arg (only when $PWD names the cwd, checked with os.path.samefile), and the arg as typed. All go through `paths.canon`. Exact and folder matches compare `paths.group_key`, which is what the engine did for `list --project` (case and NFC-insensitive on darwin and win32).
2. `--project` is matched in the CLI for list, missing, show and restore, so every form counts. `list` no longer passes project into `api.Filter`. engine/api.py is frozen and Filter.project takes one path. Filter is applied after replay anyway, so only the cheap record step runs for out-of-project files.
3. In place: `_in_place_target` also tries the canon and logical forms of --project, but only those that `_same_dir` says are the same folder as abspath(project). Writes still go to `proj/<rel>` through `safe_target`.
4. `--glob` (list and missing, read-only): an absolute or ./ ../ relative pattern is anchored (the restore matcher). A wildcard pattern with no "/" is matched against the basename, as before. A bare name with no wildcard names a file or folder of that name at any depth (component-aligned suffix). A relative wildcard pattern with "/" matches at any depth: `_glob(path, "*/" + pattern)`.
5. restore and show arguments keep their shape: an exact path or folder in any form, then the component-aligned suffix fallback (now for folders too) for non-globs. Globs stay anchored at the cwd forms and never get the any-depth rule, so a restore never widens beyond what was typed. Suffix ambiguity counts distinct matched files or folders, not records.
6. `**/` matches zero or more folders in every glob. fnmatch's `*` still crosses "/", as it does today, so existing globs keep their meaning.
7. Hint, built on posixpath.normpath of the arg: a relative glob gives the glob itself. Anything with "/" otherwise gives its last component. A bare name gives `*NAME`.

All of this was prototyped in planning on a scratch copy of HEAD. Task 1's tests fail at HEAD (12 failed on macOS). They pass with the Task 1 code alone (483 passed). Task 2's tests then fail 21 of 43, and pass with the full change. Full suite: 515 passed (HEAD 472). ruff check, ruff format --check and mypy src are clean. The CLI repro matched every case above afterwards. A stale $PWD widened nothing. A `_lookup` over 50,000 fake records takes about 40 ms.

Purpose: `unrm restore src/`, `--project .` and `list --glob NAME` work as the README and launch post promise, including on macOS temp folders and through symlinked project folders.
Output: CLI-only changes in commands.py and safety.py, a new tests/cli/test_finding.py, and canonical keys in 2 existing tests. One atomic commit.

Out of scope (owned elsewhere or deliberately not done):
- JSON error output, the 80-column wrap of the hint line, help width and --version are vty (it lands after this plan). Keep `_no_match(c, arg)` and `_ambiguous(c, arg, recs)` signatures and the message wording 'unrm: no file in the logs matches {arg}; try: unrm list --glob {hint}'. Only the hint content changes.
- --restorable, row truncation and `moved to` are vtx. Disk status is vtw. Both land after this plan.
- README, docs/design.md and the documentation of the --glob rules belong to fix-plan Phase 5.
- No engine change. api.py stays frozen. paths.py is only imported.
- Matching a logical-path log key when the user types the physical absolute path (logs keyed link/x, arg real/x). That would need log paths resolved, which the engine refuses by design (symlink_dir scenario). The unique-suffix fallback still covers it when the name is unique.

Sequencing: this is the first of four batch items to execute, and HEAD is 995e459. vtw, vtx and vty run afterwards on top of this commit, all in commands.py. Keep `recs = ...` in `_list` as one statement right after `_scan` (vtx anchors on it). Don't reformat or reorder unrelated parts of commands.py.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@/Users/keelthebananapeel/unrm/CLAUDE.md
@/Users/keelthebananapeel/unrm/docs/review/fix-plan.md
@/Users/keelthebananapeel/unrm/src/unrm/cli/commands.py
@/Users/keelthebananapeel/unrm/src/unrm/cli/safety.py
@/Users/keelthebananapeel/unrm/src/unrm/engine/paths.py

Ground rules for the executor (CLAUDE.md, non-negotiable):
- Never read, write or touch anything under ~/.claude. The tests build trees with `Tree(tmp_path / ...)` (tests/fixturegen.py) and use synthetic data only.
- No network. Install nothing. Do not push.
- Stage files explicitly and never `git add -A` (.planning/ stays out of the commit).

Current code (HEAD 995e459; line numbers are exact at this HEAD):
- commands.py imports (5-39): `fnmatch, io, json, os, posixpath, re, shlex, sys, unicodedata`, `from dataclasses import dataclass, replace`, `from unrm.engine import api`, `from unrm.engine.api import DiskStatus, FileRecord, Filter, Index, Quality, Version`. No itertools, no Callable.
- `_has_glob(p)` (~182) is kept as is.
- `_matches(path, pattern)` (~186-196) and `_keys(arg)` (~199-205) are the code being replaced. `_keys` returns `[normpath(abspath(arg)) with os.sep -> "/"]` plus `posixpath.normpath(arg)` when arg starts with "/". That second key is the Windows fix from 0013945: on Windows "/p1" is not absolute, but POSIX-written logs use such keys.
- `_select(index, missing, glob)` (~242) filters with `_matches(r.path, glob)`.
- `GlobOpt` (~284) carries the old --glob help string.
- `_list(...)` (~291-312) builds `Filter(project=..., since=..., before=...)`, where project is the abspath of --project. Then `recs = _select(_scan(c, flt), missing, glob)`.
- `_lookup(index, arg, project)` (~349-361) returns (records, flag). The flag is True only when the unique-suffix fallback ran. --project is a prefix filter over `_keys(project.as_posix())`. `as_posix()` turns `\p1` into `/p1` on Windows: keep calling `_keys` with `project.as_posix()`.
- `_no_match(c, arg)` (~364-366) builds the hint. `_ambiguous` and `_find_one` (~369-385) stay as they are. `_find_one` keeps `exact = [r for r in recs if r.path in (path, *_keys(path))]`, which now sees canonical keys.
- `_restore_select` (~521-534) unpacks `_lookup` and refuses with `_ambiguous` when the flag is set and there is more than 1 record. Careful: `_restore_select` and `restore_cmd` have a parameter named `paths` (list[str]). So import the helpers by name (`from unrm.engine.paths import canon, group_key, under`), never the module as `paths`.
- safety.py `_in_place_target(project, original)` (~182-197): it tries bases `(abspath(project), realpath(project))`, checks `_inside(norm, base)`, then `safe_target(Path(proj), rel)` and requires `str(t) == os.path.join(proj, rel)`. `plan_restore` (~220) sets `root = Path(os.path.abspath(project))` for in place and calls `_in_place_target(root, v.path)` at ~272. Pass the raw project there instead (`project or root`), so a relative `.` still has its $PWD form. safety.py already imports contextlib and os.
- engine/paths.py: `canon(path, cwd=None)` returns None for relative paths without cwd, NUL and lone surrogates. It folds /private/{var,tmp,etc}, normalizes C:\ paths to C:/ and strips `\\?\`. `group_key` applies NFC+casefold on darwin and win32 (FOLD). `under(key, prefix)` tests strict containment.
- tests/cli/fakes.py: `FakeEngine(index).install(monkeypatch)`, `record(path, versions, disk)`, `ver(path, content)` and `sample_index(claude_dir)`. The fake's own `flt.project` filter is a case-sensitive str prefix. The CLI no longer passes project, so that code goes unused (leave it).
- tests/cli/test_commands.py: `test_restore_in_place` (~187) keys the fake index with `(proj / n).as_posix()`, and `test_restore_force_with_tty_confirms` (~213) with `str(f)`. On macOS both are /private/var/... strings, which the real engine never produces. With canonical user keys they stop matching. Key them with `paths.canon(...)`, as below.
- tests/fixtures/build.py `symlink_dir` documents that the engine keeps link/ and real/ keys separate (lexical keys, no realpath aliasing). The CLI follows that and only adds user-side forms.

Observed behaviour (CLI repro in the scratchpad; T = the tree's folded /tmp/... disk path):

| command (cwd) | HEAD | prototype |
|---|---|---|
| `restore x` (link, PWD=link) | 2 files match x | T/link/x |
| `restore src` / `src/` (link) | no file in the logs matches src; try `'*src'` | T/link/src/a.py, b.py |
| `restore ./x` (link) | no match | T/link/x |
| `restore 'src/*.py'` (link) | no match; try `'**.py'` | T/link/src/a.py, b.py |
| `list --project .` (link) | no files match | the 5 T/link files |
| `restore x src/d.py --in-place --project .` (other) | nothing matches under --project . | create T/other/x, T/other/src/d.py |
| `restore x src --in-place --project .` (link) | (no match) | create real/x, real/src/a.py, b.py |
| same, PWD=other (stale) | — | nothing matches under --project . |
| `restore /private/tmp/.../other/x` | no match | T/other/x |
| `list --glob README.md` / `'*/README.md'` / `'**/README.md'` (unrelated cwd) | no files match | 3 README.md |
| `list --glob deep/**/README.md` | no files match | T/other/deep/a/b/README.md |
| `list --glob T/other/**/README.md` | only deep/a/b/README.md | other/README.md and deep/a/b/README.md |
| `list --glob src` | no files match | 3 files in src/ folders (not mysrc/) |
| `restore src` (unrelated cwd, 2 src folders) | no match | 3 files match src; be more specific |
| `restore mysrc` | no match | T/link/mysrc/c.py only |

Verified prototype of the source change (final state after both tasks; apply it by intent, anchored on identifiers):

```diff
--- a/src/unrm/cli/commands.py
+++ b/src/unrm/cli/commands.py
@@ imports
+import itertools
+from collections.abc import Callable
+from unrm.engine.paths import canon, group_key, under
@@ replaces the old _matches and _keys (keep _has_glob above them)
+def _is_abs(p: str) -> bool:
+    return p.startswith("/") or bool(re.match(r"^[A-Za-z]:", p))
+
+
+def _glob(path: str, pattern: str) -> bool:
+    """fnmatchcase ("*" also crosses "/"), where each "**/" may also match zero folders."""
+    # shortcut: tries 2**n patterns for n "**/"; fine for typed globs, else build one regex
+    parts = pattern.split("**/")
+    return any(
+        fnmatch.fnmatchcase(path, "".join(p + s for p, s in zip(parts, (*seps, ""), strict=True)))
+        for seps in itertools.product(("*/", ""), repeat=len(parts) - 1)
+    )
+
+
+def _keys(arg: str) -> list[str]:
+    """Log keys a user path may mean, canonical like log keys (canon): each of
+    safety.user_paths(arg), and the arg as typed (a POSIX-style "/x" log key on Windows)."""
+    forms = [*safety.user_paths(arg), arg.replace(os.sep, "/")]
+    return list(dict.fromkeys(k for k in map(canon, forms) if k))
+
+
+def _within(path: str, keys: list[str]) -> bool:
+    """path is one of keys or inside one, compared as group_key like the engine."""
+    g = group_key(path)
+    return any(g == k or under(g, k) for k in map(group_key, keys))
+
+
+def _matcher(arg: str) -> Callable[[str], bool]:
+    """restore/show args: an exact path or a folder (any _keys form); a glob anchored at each
+    _keys form; or a glob with no "/", matched against the basename."""
+    if _has_glob(arg) and "/" not in arg.replace(os.sep, "/"):
+        return lambda path: fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], arg)
+    keys = _keys(arg)
+    if _has_glob(arg):
+        return lambda path: any(_glob(path, k) for k in keys)
+    return lambda path: _within(path, keys)
+
+
+def _suffix_root(path: str, arg: str) -> str | None:
+    """The shallowest file or folder in path whose last components are arg, else None.
+    Whole components only: "src" never matches "mysrc"."""
+    s = "/" + posixpath.normpath(arg.replace(os.sep, "/")).strip("/")
+    i = path.find(s + "/")
+    return path[: i + len(s)] if i >= 0 else (path if path.endswith(s) else None)
+
+
+def _glob_matcher(pattern: str) -> Callable[[str], bool]:
+    """--glob: absolute or ./-relative patterns as _matcher; others match at any depth (a name
+    with no wildcard is a file or folder of that name; no "/" means the basename)."""
+    p = pattern.replace(os.sep, "/")
+    anchored = _is_abs(p) or p in (".", "..") or p.startswith(("./", "../"))
+    if anchored or ("/" not in p and _has_glob(p)):
+        return _matcher(pattern)
+    if not _has_glob(p):
+        return lambda path: _suffix_root(path, p) is not None
+    return lambda path: _glob(path, "*/" + p.rstrip("/"))
+
+
+def _in_project(files: list[FileRecord], project: Path | None) -> list[FileRecord]:
+    """Records at or under --project (any _keys form, compared like the engine)."""
+    if project is None:
+        return files
+    keys = _keys(os.path.expanduser(project.as_posix()))
+    return [r for r in files if _within(r.path, keys)]
@@ _select
-        recs = [r for r in recs if _matches(r.path, glob)]
+        m = _glob_matcher(glob)
+        recs = [r for r in recs if m(r.path)]
@@ GlobOpt
-GlobOpt = Annotated[str | None, typer.Option("--glob", help="Path or basename glob.")]
+GlobOpt = Annotated[
+    str | None, typer.Option("--glob", help="Name, path or glob; relative ones match at any depth.")
+]
@@ _list
-    flt = Filter(
-        project=Path(os.path.abspath(project)) if project else None,
-        since=parse_time(since),
-        before=parse_time(before),
-    )
-    recs = _select(_scan(c, flt), missing, glob)
+    # --project is matched here, not in the engine, so every _keys form of it counts
+    flt = Filter(since=parse_time(since), before=parse_time(before))
+    recs = _in_project(_select(_scan(c, flt), missing, glob), project)
@@ _lookup
-    """(records, by_suffix): direct matches, else (non-glob only) a unique-suffix fallback.
+    """(records, ambiguous): direct matches, else (non-glob only) files whose path ends with arg
+    or that sit in a folder that does; ambiguous if those are 2+ different files or folders.
     --project filters first, so a suffix unique under it isn't called ambiguous."""
-    files = list(index.files.values())
-    if project is not None:
-        pres = tuple(k.rstrip("/") + "/" for k in _keys(project.as_posix()))
-        files = [r for r in files if r.path.startswith(pres)]
-    recs = [r for r in files if _matches(r.path, arg)]
+    files = _in_project(list(index.files.values()), project)
+    m = _matcher(arg)
+    recs = [r for r in files if m(r.path)]
     if recs or _has_glob(arg):
         return recs, False
-    suffix = "/" + arg.lstrip("/")
-    return [r for r in files if r.path.endswith(suffix)], True
+    roots = {r.path: _suffix_root(r.path, arg) for r in files}
+    recs = [r for r in files if roots[r.path]]
+    return recs, len({roots[r.path] for r in recs}) > 1
@@ _no_match
-    hint = shlex.quote("*" + arg.rstrip("/").rsplit("/", 1)[-1])
+    # a list --glob that searches wider: relative globs and bare names match at any depth there
+    p = posixpath.normpath(arg.replace(os.sep, "/"))
+    name = p.rsplit("/", 1)[-1]
+    if _has_glob(p) and not _is_abs(p):
+        q = p
+    elif "/" in p:
+        q = name
+    else:
+        q = "*" + name
+    hint = shlex.quote(q)
@@ _restore_select
-        recs, by_suffix = _lookup(index, p, project)
-        if by_suffix and len(recs) > 1:
+        recs, ambiguous = _lookup(index, p, project)
+        if ambiguous:
--- a/src/unrm/cli/safety.py
+++ b/src/unrm/cli/safety.py
@@ imports
+from unrm.engine.paths import canon
@@ above _in_place_target
+def user_paths(arg: str) -> list[str]:
+    """Absolute forms a user path argument may name: abspath, realpath and, for a relative arg,
+    joined to $PWD when that is the cwd (the logical path through a symlinked folder)."""
+    out = [os.path.abspath(arg)]
+    with contextlib.suppress(OSError, ValueError):  # ValueError: embedded NUL
+        out.append(os.path.realpath(arg))
+    pwd = os.environ.get("PWD")
+    if pwd and not os.path.isabs(arg) and _same_dir(pwd, os.curdir):
+        out.append(os.path.join(pwd, arg))
+    return list(dict.fromkeys(out))
+
+
+def _same_dir(a: str, b: str) -> bool:
+    try:
+        return os.path.samefile(a, b)
+    except (OSError, ValueError):
+        return False
@@ _in_place_target
     proj = os.path.abspath(project)
-    for base in dict.fromkeys((proj, os.path.realpath(project))):
+    # log keys are canonical (/private/tmp -> /tmp) and may use a symlinked folder's logical
+    # path: also try those forms of project when they are the same folder
+    forms = [os.path.normpath(k) for k in map(canon, user_paths(str(project))) if k]
+    same = [b for b in forms if _same_dir(b, proj)]
+    for base in dict.fromkeys((proj, os.path.realpath(project), *same)):
@@ plan_restore
-        t = _in_place_target(root, v.path) if in_place else safe_target(root, v.path)
+        t = _in_place_target(project or root, v.path) if in_place else safe_target(root, v.path)
```

Verified test changes in tests/cli/test_commands.py (Task 1):
- The import becomes `from unrm.engine import api, paths`.
- test_restore_in_place: `p_new, p_keep = (paths.canon((proj / n).as_posix()) or "" for n in ("new.txt", "keep.txt"))`. This replaces the line that ends with `# engine keys`.
- test_restore_force_with_tty_confirms: `k = paths.canon(str(f)) or ""  # engine key: /private/var/... is /var/... on macOS`, then `eng.index.files[k] = record(k, [ver(k, b"new")], DiskStatus.CHANGED)`. The CLI args stay `str(f)` and `str(proj)`.

Verified new test file tests/cli/test_finding.py (ruff-formatted). Task 1 writes everything except the 5 item-16 test functions marked below. Task 2 adds those:

```python
"""Fix-plan 15/16: user path args match log keys (canon, realpath, $PWD); --glob/suffix rules."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.fixturegen import Tree
from unrm.cli.commands import app
from unrm.engine import paths

from .fakes import FakeEngine, record, sample_index, ver

runner = CliRunner()
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlinks and $PWD")


def run(*args: str):
    return runner.invoke(app, list(args))


def paths_of(r) -> list[str]:
    d = json.loads(r.stdout)
    return sorted(i["path"] for i in d.get("items", d.get("files", [])))


# --- 15: a project reached through a symlinked folder --------------------------


@pytest.fixture
def linked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Logs use the logical path of a symlinked folder; the shell is in it ($PWD), so
    os.getcwd() is the physical folder. On macOS tmp_path is also under /private/var."""
    t = Tree(tmp_path / "t")
    real = t.disk / "real"
    (real / "src").mkdir(parents=True)
    link = t.disk / "link"
    link.symlink_to(real, target_is_directory=True)
    s = t.session(cwd=str(link))
    for name in ("x", "src/a.py", "src/b.py", "mysrc/c.py"):
        s.write(name, name + "\n")
    o = t.session(cwd=str(t.disk / "other"))  # same names elsewhere: suffix fallback is ambiguous
    o.write("x", "ox\n")
    o.write("src/d.py", "d\n")
    t.finish()
    monkeypatch.setenv("UNRM_CLAUDE_DIR", str(t.claude))
    monkeypatch.chdir(link)
    monkeypatch.setenv("PWD", str(link))
    key = paths.canon(str(link))
    assert key is not None
    return t, key


@posix_only
@pytest.mark.parametrize(
    ("args", "want"),
    [
        (("restore", "x"), ["x"]),
        (("restore", "./x"), ["x"]),
        (("restore", "src"), ["src/a.py", "src/b.py"]),
        (("restore", "src/"), ["src/a.py", "src/b.py"]),
        (("restore", "src/*.py"), ["src/a.py", "src/b.py"]),
        (("restore", "x", "--project", "."), ["x"]),
        (("list", "--project", "."), ["mysrc/c.py", "src/a.py", "src/b.py", "x"]),
        (("list", "--glob", "./src"), ["src/a.py", "src/b.py"]),  # ./ anchors at the cwd
    ],
)
def test_symlinked_cwd_args_match(linked, args: tuple[str, ...], want: list[str]) -> None:
    _, key = linked
    extra = ("--dry-run",) if args[0] == "restore" else ()
    r = run(*args, *extra, "--json")
    assert r.exit_code == 0, r.output
    assert paths_of(r) == [f"{key}/{w}" for w in want]


@posix_only
def test_symlinked_cwd_absolute_show_and_in_place(linked) -> None:
    t, key = linked
    r = run("show", str(t.disk / "link" / "x"), "--json")  # as typed: /private/... on macOS
    assert r.exit_code == 0 and json.loads(r.stdout)["path"] == f"{key}/x"
    r = run("restore", "x", "--in-place", "--project", ".", "--dry-run", "--json")
    assert r.exit_code == 0, r.output
    (item,) = json.loads(r.stdout)["items"]
    assert item["action"] == "create" and Path(item["target"]) == t.disk / "real" / "x"


@posix_only
def test_stale_pwd_never_widens(linked, monkeypatch: pytest.MonkeyPatch) -> None:
    t, _ = linked
    monkeypatch.setenv("PWD", str(t.disk / "other"))  # not the cwd: ignored
    r = run("restore", "x", "--dry-run")
    assert r.exit_code == 1 and "2 files match" in r.stderr
    r = run("restore", "x", "--in-place", "--project", ".", "--dry-run")
    assert r.exit_code == 1 and "--project" in r.stderr
    assert run("list", "--project", ".", "--json").exit_code == 1


# --- 16: --glob and suffix rules (fake engine, unrelated cwd) ----------------

FILES = [
    "/w/proj/README.md",
    "/w/proj/docs/README.md",
    "/w/proj/deep/a/b/README.md",
    "/w/proj/READMEs/x.txt",
    "/w/proj/src/a.py",
    "/w/proj/src/lib/b.py",
    "/w/proj/mysrc/c.py",
    "/w/other/src/d.py",
    "/tmp/p/t.txt",
]
READMES = ["/w/proj/README.md", "/w/proj/deep/a/b/README.md", "/w/proj/docs/README.md"]


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeEngine:
    claude = tmp_path / "claude"
    claude.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.delenv("PWD", raising=False)
    monkeypatch.setenv("UNRM_CLAUDE_DIR", str(claude))
    index = sample_index(claude)
    index.files = {p: record(p, [ver(p, b"x\n")]) for p in FILES}
    return FakeEngine(index).install(monkeypatch)


# Task 2 adds from here ... (test_glob_rules, test_restore_suffix_rules,
# test_restore_suffix_ambiguous, test_no_match_hint, test_hint_finds_files)
@pytest.mark.parametrize(
    ("pattern", "want"),
    [
        ("README.md", READMES),  # no wildcard: an exact basename, at any depth
        ("*/README.md", READMES),
        ("**/README.md", READMES),
        ("docs/README.md", ["/w/proj/docs/README.md"]),
        ("deep/**/README.md", ["/w/proj/deep/a/b/README.md"]),
        ("deep/a/**/b/README.md", ["/w/proj/deep/a/b/README.md"]),  # "**/" = zero folders
        ("/w/proj/**/README.md", READMES),
        ("src", ["/w/other/src/d.py", "/w/proj/src/a.py", "/w/proj/src/lib/b.py"]),
        ("src/", ["/w/other/src/d.py", "/w/proj/src/a.py", "/w/proj/src/lib/b.py"]),
        ("src/*.py", ["/w/other/src/d.py", "/w/proj/src/a.py", "/w/proj/src/lib/b.py"]),
        ("/w/proj/src", ["/w/proj/src/a.py", "/w/proj/src/lib/b.py"]),
        ("READMEs", ["/w/proj/READMEs/x.txt"]),
        (
            "*.py",
            ["/w/other/src/d.py", "/w/proj/mysrc/c.py", "/w/proj/src/a.py", "/w/proj/src/lib/b.py"],
        ),
        ("/private/tmp/p/*.txt", ["/tmp/p/t.txt"]),
        ("./README.md", []),  # ./ anchors at the cwd, which has no logs
        ("ysrc", []),
        ("rc", []),
    ],
)
def test_glob_rules(fake, pattern: str, want: list[str]) -> None:
    r = run("list", "--glob", pattern, "--json")
    assert r.exit_code == (0 if want else 1), r.output
    assert paths_of(r) == want


@pytest.mark.parametrize(
    ("arg", "want"),
    [
        ("proj/src", ["/w/proj/src/a.py", "/w/proj/src/lib/b.py"]),  # a folder suffix
        ("lib/", ["/w/proj/src/lib/b.py"]),
        ("mysrc", ["/w/proj/mysrc/c.py"]),  # never "src"
        ("deep", ["/w/proj/deep/a/b/README.md"]),
        ("c.py", ["/w/proj/mysrc/c.py"]),
        ("/private/tmp/p/t.txt", ["/tmp/p/t.txt"]),
    ],
)
def test_restore_suffix_rules(fake, arg: str, want: list[str]) -> None:
    r = run("restore", arg, "--dry-run", "--json")
    assert r.exit_code == 0, r.output
    assert paths_of(r) == want


@pytest.mark.parametrize("arg", ["src", "README.md"])
def test_restore_suffix_ambiguous(fake, arg: str) -> None:
    r = run("restore", arg, "--dry-run")
    assert r.exit_code == 1 and "files match" in r.stderr


@pytest.mark.parametrize(
    ("arg", "hint"),
    [
        ("nope.py", "'*nope.py'"),
        ("./nope.py", "'*nope.py'"),
        ("old/src/", "src"),
        ("/x/y/README.md", "README.md"),
        ("zz/*.py", "'zz/*.py'"),
        ("/zz/*.py", "'*.py'"),
    ],
)
def test_no_match_hint(fake, arg: str, hint: str) -> None:
    r = run("restore", arg, "--dry-run")
    assert r.exit_code == 1
    assert f"try: unrm list --glob {hint}" in " ".join(r.stderr.split())


def test_hint_finds_files(fake) -> None:
    for arg, hint in (("old/src/", "src"), ("/x/y/README.md", "README.md"), ("/zz/*.py", "*.py")):
        assert run("restore", arg, "--dry-run").exit_code == 1
        assert run("list", "--glob", hint, "--json").exit_code == 0
# ... Task 2 adds up to here


def test_project_case_follows_engine(fake) -> None:
    r = run("list", "--project", "/W/PROJ/src", "--json")
    assert r.exit_code == (0 if paths.FOLD else 1)
```

(The two `# Task 2 adds ...` marker comments are for this plan only. Don't put them in the file.)

Notes on the tests:
- `" ".join(r.stderr.split())` keeps the hint assertions independent of Rich's 80-column stderr wrap (vty owns that wrap).
- Windows: the linked tests are posix_only (symlink privilege, no $PWD, and getcwd keeps the logical path there anyway). The fake-engine tests run everywhere. Absolute patterns like `/w/proj/**` and `/private/tmp/...` match through the as-typed canon key. test_project_case_follows_engine expects a match on darwin and win32 (FOLD) and no match on Linux.
</context>

<tasks>

<task type="tracer" tdd="true">
  <name>Task 1: Item 15 end-to-end: user path args and --project through canon, realpath and $PWD, including in place</name>
  <files>tests/cli/test_finding.py, tests/cli/test_commands.py, src/unrm/cli/safety.py, src/unrm/cli/commands.py</files>
  <read_first>src/unrm/cli/commands.py (imports, _has_glob, _matches, _keys, _select, _list, _lookup, _find_one, _restore_select), src/unrm/cli/safety.py (imports, _inside, _in_place_target, plan_restore), src/unrm/engine/paths.py, tests/cli/fakes.py, tests/cli/test_commands.py (env fixture, test_restore_in_place, test_restore_force_with_tty_confirms, test_suffix_with_project_disambiguates), tests/fixturegen.py (Tree, Session.write)</read_first>
  <behavior>
    - From a shell in a symlinked folder (chdir(link), PWD=link), restore x, ./x, src, src/, 'src/*.py', restore x --project ., list --project . and list --glob ./src return exactly the link-keyed files (8 parametrized cases)
    - show with the absolute path as typed (/private/var/... on macOS) finds the canonical record. restore x --in-place --project . --dry-run plans create at real/x
    - A $PWD that is not the cwd is ignored: restore x still says "2 files match". In-place and list with --project . match nothing (exit 1, nothing from other/)
    - list --project /W/PROJ/src matches on darwin and win32 and not on Linux (the engine's group_key rule, now applied in the CLI)
    - The 2 in-place tests in test_commands.py pass with canonical fake keys. test_suffix_with_project_disambiguates (Windows /p1) still passes
  </behavior>
  <action>
RED first:
- Create tests/cli/test_finding.py from the verified file in context, minus the 5 item-16 test functions (test_glob_rules, test_restore_suffix_rules, test_restore_suffix_ambiguous, test_no_match_hint, test_hint_finds_files). Keep the header, the linked fixture and its 3 tests, FILES, READMES, the fake fixture and test_project_case_follows_engine.
- Make the 2 key edits in tests/cli/test_commands.py listed in context, and the `paths` import.
- Run the verify command and confirm RED: on macOS, 12 failed. That is 10 in test_finding (all 8 linked params, the absolute/in-place test, the case test), plus test_restore_in_place and test_restore_force_with_tty_confirms. test_stale_pwd_never_widens passes at HEAD; it guards against widening. On Linux the counts are lower (no /private alias, no FOLD). That is fine.

GREEN, implementing fix-plan 15:
1. safety.py: add `from unrm.engine.paths import canon`. Add the public `user_paths(arg)` and private `_same_dir(a, b)` above `_in_place_target`, exactly as in the prototype. realpath goes inside contextlib.suppress(OSError, ValueError), because realpath raises ValueError on an embedded NUL. $PWD is joined only for a relative arg and only when `_same_dir(pwd, os.curdir)`. In `_in_place_target`, keep every existing check. Extend the base tuple with the canon forms of `user_paths(str(project))`, passed through os.path.normpath (so Windows separators match `_inside`), kept only when `_same_dir(form, proj)`. Keep the one-line why-comment. In plan_restore, change the call to pass `project or root`, so a relative `.` keeps its $PWD form. root is unchanged and still the abspath. Do not change any public signature: plan_restore, safe_target and apply_plan stay as they are. user_paths is additive.
2. commands.py: add `from collections.abc import Callable` and `from unrm.engine.paths import canon, group_key, under`. Import by name: a module named paths would be shadowed by the `paths` parameters of restore_cmd and _restore_select. Replace the old `_matches` helper and `_keys` with `_keys`, `_within`, `_matcher` and `_in_project` from the prototype. At this step, `_matcher`'s anchored-glob branch uses plain `fnmatch.fnmatchcase(path, k)` over each key; Task 2 swaps in `_glob`. `_keys` = canon over `safety.user_paths(arg)` plus `arg.replace(os.sep, "/")` as typed, deduped with dict.fromkeys, Nones dropped. The as-typed form keeps the 0013945 Windows behaviour (POSIX "/p1" keys, and "C:/..." keys on POSIX). `_in_project` applies os.path.expanduser to `project.as_posix()`, which keeps the engine's old expanduser for list, and compares with `_within` (group_key, at or under).
3. commands.py call sites: `_select` uses a matcher built once (`m = _matcher(glob)` here; Task 2 changes it to `_glob_matcher`). `_list` builds Filter with since and before only, plus the one-line why-comment. It keeps a single statement, `recs = _in_project(_select(_scan(c, flt), missing, glob), project)`. `_lookup` filters with `_in_project`, then matches with a matcher built once per arg. Leave its suffix fallback and its return value as they are for now (Task 2). Leave `_find_one` unchanged.
4. Leave `import posixpath` in place, though ruff will flag it as unused until Task 2 uses it again. Run lint only in Task 3.

Why the user-side forms are safe (threat model T-261215-vtv-02 and -06): realpath and $PWD forms always name the same on-disk location as the argument, and the in-place extra bases need os.path.samefile with the project. The /private fold is the engine's own lexical rule. On Linux, /tmp and /private/tmp are different folders, so samefile keeps a folded base out of in-place.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm && uv run pytest -q tests/cli/test_finding.py tests/cli/test_commands.py tests/cli/test_safety.py   # [HEAD: test_finding.py absent. After RED step EXPECT 12 failed on macOS (10 test_finding + 2 test_commands). Final EXPECT 0 failed; test_finding.py EXPECT==11 passed]</automated>
    <automated>cd /Users/keelthebananapeel/unrm && C=src/unrm/cli/commands.py F=src/unrm/cli/safety.py && [ "$(grep -v '^\s*#' $C | grep -cF 'def _matches(')" -eq 0 ] && [ "$(grep -v '^\s*#' $C | grep -cF 'def _in_project(')" -eq 1 ] && [ "$(grep -v '^\s*#' $C | grep -cF 'project=Path(os.path.abspath(project))')" -eq 0 ] && [ "$(grep -v '^\s*#' $C | grep -cF 'from unrm.engine.paths import canon, group_key, under')" -eq 1 ] && [ "$(grep -v '^\s*#' $F | grep -cF 'def user_paths(')" -eq 1 ] && [ "$(grep -v '^\s*#' $F | grep -cF '_in_place_target(project or root, v.path)')" -eq 1 ]   # [HEAD=1,0,1,0,0,0 EXPECT==0,1,0,1,1,1]</automated>
  </verify>
  <done>All 11 Task-1 tests in tests/cli/test_finding.py pass on macOS, so the symlinked-folder fixture matches restore x, restore src and --project . (and the in-place plan). The rest of tests/cli passes, including test_suffix_with_project_disambiguates. A stale $PWD matches nothing extra.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 2: Item 16: --glob names and '**/', component-aligned folder suffixes, a hint that searches wider</name>
  <files>tests/cli/test_finding.py, src/unrm/cli/commands.py</files>
  <read_first>src/unrm/cli/commands.py (the Task 1 helpers, _select, GlobOpt, _lookup, _no_match, _restore_select), tests/cli/test_finding.py, tests/cli/test_commands.py (test_list_filters, test_restore_unique_suffix_and_hint, test_restore_ambiguous_suffix, test_show_no_match_and_ambiguous)</read_first>
  <behavior>
    - list --glob README.md, '*/README.md' and '**/README.md' all give the 3 README.md files at any depth, never READMEs/x.txt
    - '**/' matches zero folders: deep/a/**/b/README.md and /w/proj/**/README.md (which includes /w/proj/README.md)
    - list --glob src and src/ give the files in folders named src (not mysrc). 'src/*.py' matches at any depth. /w/proj/src stays anchored. ./README.md stays anchored at the cwd (no match). /private/tmp/p/*.txt matches the folded /tmp key. ysrc and rc match nothing
    - restore proj/src, lib/, mysrc, deep, c.py and /private/tmp/p/t.txt each resolve to exactly the listed files. restore src (2 folders) and README.md (3 files) are refused as ambiguous
    - The no-match hint: nope.py and ./nope.py give '*nope.py'. old/src/ gives src. /x/y/README.md gives README.md. zz/*.py gives 'zz/*.py'. /zz/*.py gives '*.py'. Each hinted list command finds files in the test index
    - Existing tests keep passing unchanged: test_restore_unique_suffix_and_hint still sees "unrm list --glob '*nope.py'", "2 files match" for gone.py, and show of /proj/* is still ambiguous
  </behavior>
  <action>
RED first: add the 5 item-16 test functions from the verified file in context to tests/cli/test_finding.py, between the fake fixture and test_project_case_follows_engine, without the plan-only marker comments. Run the verify command and confirm RED: 21 failed, 22 passed in test_finding.py.

GREEN, implementing fix-plan 16 in commands.py (prototype in context):
1. Add `import itertools`, then `_is_abs(p)` (leading "/" or a drive letter, the same regex the old helper used inline) and `_glob(path, pattern)`. `_glob` splits on "**/" and tries every choice of "*/" (one or more folders, since fnmatch's `*` crosses "/") or "" (zero folders) per occurrence, using zip(..., strict=True), which ruff B905 wants. Keep the `# shortcut:` comment that names the 2**n limit and the upgrade path (one regex).
2. In `_matcher`, change the anchored-glob branch to `_glob(path, k)` over each key. Basename globs (no "/") and non-globs stay as Task 1 left them.
3. Add `_suffix_root(path, arg)`: posixpath.normpath of the arg with os.sep turned into "/", stripped of slashes, with "/" prepended. It returns the shallowest folder prefix where that string plus "/" occurs, else the whole path when it ends with it, else None. Whole components only.
4. Add `_glob_matcher(pattern)` per decided semantics 4. It sends absolute, ".", "..", "./..." and "../..." patterns, and wildcard patterns with no "/", to `_matcher(pattern)`. A bare name with no wildcard matches when `_suffix_root(path, p)` is not None. A relative wildcard pattern with "/" matches through `_glob(path, "*/" + p.rstrip("/"))`. `_select` builds `_glob_matcher(glob)` once. Only --glob uses the any-depth rule; restore and show never do.
5. `_lookup` fallback, for non-globs only, when there are no direct matches: map each file under the project to `_suffix_root(r.path, arg)`, keep the files with a root, and return (those files, number of distinct roots > 1). Rewrite the docstring to say (records, ambiguous). In `_restore_select`, unpack the second value as `ambiguous` and refuse with `_ambiguous` when it is True. `_find_one` ignores the second value and still needs exactly one record.
6. `_no_match`: build the hint as in decided semantics 7, from posixpath.normpath of the arg with os.sep turned into "/". Keep `shlex.quote` and the `_e()` escaping, so a hostile argument can't inject markup (red-team note). Keep the message wording and the function signature (vty edits this function after us).
7. Replace the old --glob help string with "Name, path or glob; relative ones match at any depth." (GlobOpt, wrapped as ruff format wants).

Never let restore widen (T-261215-vtv-01, -03). The folder suffix is component-aligned (`src` never matches `mysrc`), ambiguity counts distinct folders, and restore globs stay anchored at the cwd forms.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm && uv run pytest -q tests/cli/   # [After RED step EXPECT test_finding.py 21 failed, 22 passed. Final EXPECT 0 failed; test_finding.py EXPECT==43 passed]</automated>
    <automated>cd /Users/keelthebananapeel/unrm && C=src/unrm/cli/commands.py && [ "$(grep -v '^\s*#' $C | grep -cF 'def _glob_matcher(')" -eq 1 ] && [ "$(grep -v '^\s*#' $C | grep -cF 'def _suffix_root(')" -eq 1 ] && [ "$(grep -v '^\s*#' $C | grep -cF 'def _glob(')" -eq 1 ] && [ "$(grep -v '^\s*#' $C | grep -cF 'by_suffix')" -eq 0 ] && [ "$(grep -v '^\s*#' $C | grep -cF '"Path or basename glob."')" -eq 0 ] && [ "$(grep -v '^\s*#' $C | grep -cF 'shlex.quote(')" -eq 1 ]   # [HEAD=0,0,0,3,1,1 EXPECT==1,1,1,0,0,1]</automated>
  </verify>
  <done>All 43 tests in tests/cli/test_finding.py pass, together with the rest of tests/cli: the parametrized --glob, suffix and hint cases plus Task 1's symlink cases. The existing hint, ambiguity and filter tests in test_commands.py pass unchanged.</done>
</task>

<task type="auto">
  <name>Task 3: Full gates, CLI spot-check, one atomic commit</name>
  <files>tests/cli/test_finding.py, tests/cli/test_commands.py, src/unrm/cli/safety.py, src/unrm/cli/commands.py</files>
  <read_first>git status and git diff of the 4 files only</read_first>
  <action>
1. Run the full gates: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`. Fix only what they flag in the 4 files. Expected: posixpath is used again and the F401 is gone. ruff format may rewrap the GlobOpt line, which is fine.
2. Optional spot-check, on synthetic data only, under the session scratchpad. Never ~/.claude, and use dry runs only. Build a Tree with a symlinked folder, cd into the link with PWD set to it, and run `uv run --project /Users/keelthebananapeel/unrm unrm --claude-dir <tree>/.claude restore src --dry-run`, then `list --project .`, then `list --glob README.md` from an unrelated cwd. Expect the results in the context table.
3. Commit exactly the 4 files, staged by explicit path (never `git add -A`; .planning/ stays out). Commit message:
   subject: fix(cli): match user paths like log paths; --glob names, **/ and folder suffixes (fix-plan 15, 16)
   body, one line each:
   - user path args and --project go through engine paths.canon, plus realpath and $PWD when $PWD is the cwd, so /private/tmp, relative args and --project . match from symlinked folders (SE#7, FE L2)
   - --in-place also accepts canonical and logical forms of --project that are the same folder (samefile)
   - --glob: a name with no wildcard is a file or folder of that name at any depth; relative globs match at any depth; **/ matches zero or more folders (FT#1, SE#8)
   - restore/show suffix fallback matches folders on whole components; ambiguity counts distinct files or folders
   - the no-match hint suggests a list --glob that searches wider
   - tests: tests/cli/test_finding.py (symlinked-folder fixture, parametrized glob/suffix/hint); 2 in-place tests use canonical keys
   trailer (last line): Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
4. Do not push. Do not edit docs/review/fix-plan.md, PROGRESS.md, STATE, ROADMAP or BATCH files. The orchestrator records progress.
  </action>
  <verify>
    <automated>cd /Users/keelthebananapeel/unrm && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy src && [ "$(git show --stat --format= HEAD | grep -c '|')" -eq 4 ] && [ "$(git log -1 --format=%B | grep -cF 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>')" -eq 1 ] && [ "$(git log -1 --format=%s | grep -cF 'fix-plan 15, 16')" -eq 1 ]   # [HEAD 995e459: 9 files, subject without 'fix-plan 15, 16' (count 0). EXPECT 4 files, trailer==1, subject==1; pytest EXPECT 515 passed on this Mac (HEAD=472); every gate exits 0]</automated>
  </verify>
  <done>The full test suite (515 on this Mac), ruff check, ruff format --check and mypy src all pass. One commit holds exactly the 4 files, with the subject and trailer above. Nothing is pushed and nothing under ~/.claude is touched.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| user argv / environment -> CLI matcher | Path args, --project, --glob and $PWD are user-controlled and trusted-ish (ASVS L1). They select which logged files a restore plans. The risk is selecting files the user didn't name. |
| transcript paths -> restore targets | Unchanged: log paths stay untrusted and lexical-only (paths.canon). Every write still goes through safe_target under the chosen root. In place, it is still limited to --project and to missing files. |

ASVS L1 assessment: no high-severity item. The change only affects which records are selected. The write gate (safe_target, `_inside`, claude-dir refusal, create-only in place, --force confirm) is unchanged, except for extra in-place bases that must name the same folder.

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261215-vtv-01 | Elevation (restore widened) | `_lookup` suffix fallback, `_suffix_root` | medium | mitigate | Suffixes match whole components only ("/" + arg + "/" or a path ending in "/" + arg), so `src` never matches `mysrc/`. Ambiguity counts distinct matched files or folders, and restore refuses with "be more specific". Tests: test_restore_suffix_rules (mysrc), test_restore_suffix_ambiguous, test_symlinked_cwd_args_match (mysrc/c.py excluded from `restore src`) |
| T-261215-vtv-02 | Spoofing (stale or forged $PWD) | safety.user_paths, `_in_place_target` | medium | mitigate | $PWD is used only for a relative arg and only when os.path.samefile($PWD, cwd). In-place extra bases are used only when samefile(base, abspath(project)). Test: test_stale_pwd_never_widens (restore stays ambiguous, --project . matches nothing, in place included) |
| T-261215-vtv-03 | Elevation (any-depth globs) | `_glob_matcher` | low | mitigate | The any-depth rule applies to --glob only, which lists and never writes. restore and show globs stay anchored at the cwd forms, and restore non-globs keep "direct, else unique suffix" |
| T-261215-vtv-04 | Tampering (symlinked arg) | realpath form in user_paths | low | accept | A symlinked folder arg (e.g. `src` -> elsewhere) also matches logs under its target. That is the same on-disk location the user named. Writes still go to a fresh folder, or in place only under --project through safe_target |
| T-261215-vtv-05 | Tampering (case variants) | `_within` group_key compare | low | accept | Case and NFC folding on darwin and win32 is the engine's own key rule (it merges such paths into one record) and was already used by `list --project`. In place, `_inside` stays case-sensitive on POSIX, so a case-variant --project is refused there, never written to a different folder |
| T-261215-vtv-06 | Tampering (/private fold on Linux) | canon forms of --project in place | low | mitigate | canon folds /private/tmp lexically on every OS (engine rule). The in-place base is used only when samefile says it is the same folder, which keeps it out on Linux, where /tmp and /private/tmp differ |
| T-261215-vtv-07 | Tampering (terminal injection) | `_no_match` hint | low | mitigate | The hint is still built with shlex.quote and printed through `_e()` (clean + Rich escape), as red-team round 4 verified. Only its content rule changes |
| T-261215-vtv-08 | Denial of service | `_glob` with many "**/" | low | accept | 2**n fnmatch patterns for n "**/" in the user's own typed argument, on a local CLI. Documented with a `shortcut:` comment and an upgrade path (one regex) |
| T-261215-vtv-SC | Tampering | npm/pip/cargo installs | high | accept | No package installs or dependency changes. itertools and collections.abc are stdlib, so the package-legitimacy gate does not apply |
</threat_model>

<verification>
- `uv run pytest -q tests/cli/test_finding.py` [HEAD: file absent. Task 1 RED EXPECT 10 failed in the file on macOS. Task 2 RED EXPECT 21 failed / 22 passed. Final EXPECT 43 passed]
- `uv run pytest -q tests/cli/test_commands.py -k "in_place or force_with_tty or suffix_with_project or unique_suffix_and_hint or ambiguous_suffix or list_filters or show_no_match"` [final EXPECT all passed]
- Source gates (comment lines filtered): `def _matches(` HEAD=1 EXPECT==0. `by_suffix` HEAD=3 EXPECT==0. `project=Path(os.path.abspath(project))` HEAD=1 EXPECT==0. The old --glob help string HEAD=1 EXPECT==0. `def _matcher(`, `def _glob_matcher(`, `def _suffix_root(`, `def _in_project(`, `def _glob(` HEAD=0 EXPECT==1 each. safety.py `def user_paths(` HEAD=0 EXPECT==1. `_in_place_target(project or root, v.path)` HEAD=0 EXPECT==1
- `git diff --quiet HEAD~1 HEAD -- src/unrm/engine/` exits 0 (no engine change)
- Full gates: `uv run pytest -q` (EXPECT 515 passed on this Mac, HEAD=472), `uv run ruff check . && uv run ruff format --check .`, `uv run mypy src`: all exit 0
- `git show --stat HEAD` lists exactly the 4 files, and the message ends with the Co-Authored-By line. Nothing is pushed.
</verification>

<success_criteria>
- A fixture in a symlinked folder (and, on macOS, under /private/var): `restore x`, `restore src` and `--project .` all match, and in place plans the physical path.
- `--glob NAME` (no wildcard), `*/NAME` and `**/NAME` find files at any depth. `**/` matches zero or more folders. Folder names are suffix-matched on whole components. The hint names a command that finds files.
- Restore never selects files the user didn't name: component-aligned suffixes, ambiguity refusal, anchored restore globs, and samefile-checked $PWD and in-place bases.
- Windows keys are kept: /p1 and \p1 POSIX-style --project keys still match, and canon handles C:/ drive keys.
- No engine or api.py change and no new dependency. One atomic commit with all gates green. ~/.claude untouched, no network, not pushed.
</success_criteria>

<output>
Create `/Users/keelthebananapeel/unrm/.planning/quick/261215-vtv-fix-plan-items-15-16-finding-files/261215-vtv-SUMMARY.md` when done
</output>
