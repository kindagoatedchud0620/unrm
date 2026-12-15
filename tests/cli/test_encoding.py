"""RT-33: a non-UTF-8 stdout must never fail a command after files are written."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.fixturegen import Tree


def _tree(tmp_path: Path) -> Tree:
    t = Tree(tmp_path / "t")
    s = t.session()
    s.write("café/日本.txt", "x\n")
    s.write("café/fox🦊.txt", "y\n")
    return t.finish()


def _run(tmp_path: Path, claude: Path, enc: str, *args: str) -> subprocess.CompletedProcess[bytes]:
    env = dict(os.environ)
    for k in ("PYTHONUTF8", "PYTHONIOENCODING", "UNRM_CLAUDE_DIR", "CLAUDE_CONFIG_DIR"):
        env.pop(k, None)
    env["PYTHONIOENCODING"] = enc
    env["HOME"] = str(tmp_path)
    return subprocess.run(
        [sys.executable, "-m", "unrm", "--claude-dir", str(claude), *args],
        capture_output=True,
        cwd=tmp_path,
        env=env,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize(
    ("enc", "name", "content"),
    [("cp1252", "日本.txt", "x\n"), ("cp1252", "fox🦊.txt", "y\n"), ("ascii", "日本.txt", "x\n")],
)
def test_restore_json_non_utf8_stdout(tmp_path: Path, enc: str, name: str, content: str) -> None:
    t = _tree(tmp_path)
    out = tmp_path / "out"
    r = _run(tmp_path, t.claude, enc, "restore", "--to", str(out), "--json", name)
    err = r.stderr.decode("utf-8", errors="replace")
    assert r.returncode == 0, err
    assert b"Traceback" not in r.stderr, err
    d = json.loads(r.stdout.decode(enc))
    (item,) = d["items"]
    assert item["action"] == "create"
    assert item["path"].replace("\\", "/").endswith(f"café/{name}")
    assert Path(item["target"]).read_text(encoding="utf-8") == content


def test_list_non_utf8_stdout(tmp_path: Path) -> None:
    t = _tree(tmp_path)
    r = _run(tmp_path, t.claude, "ascii", "--no-color", "list")
    err = r.stderr.decode("utf-8", errors="replace")
    assert r.returncode == 0, err
    assert b"Traceback" not in r.stderr, err
    assert b"\\u65e5\\u672c" in r.stdout
