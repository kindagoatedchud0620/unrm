"""Release smoke test: run against an installed wheel/sdist (no project, no network)."""

import subprocess
import sys
import tempfile
from pathlib import Path

import unrm
from unrm.engine import api

with tempfile.TemporaryDirectory() as d:
    claude = Path(d) / ".claude"
    (claude / "projects").mkdir(parents=True)
    idx = api.scan(claude)
    assert idx.files == {}, idx.files
    out = subprocess.run(
        [sys.executable, "-m", "unrm", "--claude-dir", str(claude), "doctor"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.returncode == 0, out.stderr
print("smoke ok", unrm.__version__)
