"""Time api.scan on a claude dir. Prints counts and timings only, never paths or content.

uv run python scripts/bench.py --claude-dir ~/.claude -n 5
"""

from __future__ import annotations

import argparse
import statistics
import time
from collections import Counter
from pathlib import Path

from unrm.engine import api


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--claude-dir", type=Path, default=Path.home() / ".claude")
    ap.add_argument("-n", type=int, default=5)
    args = ap.parse_args()
    times = []
    for _ in range(args.n):
        t0 = time.perf_counter()
        idx = api.scan(args.claude_dir.expanduser())
        times.append(time.perf_counter() - t0)
    st = idx.stats
    quality = Counter(r.best.quality.value if r.best else "none" for r in idx.files.values())
    disk = Counter(r.disk.value for r in idx.files.values())
    print(f"runs={args.n} median={statistics.median(times):.3f}s min={min(times):.3f}s")
    print(
        f"transcripts={st.transcripts} sessions={st.sessions} lines={st.lines} parsed={st.parsed}"
    )
    print(f"garbled={st.garbled} duplicates={st.duplicates} files={len(idx.files)}")
    print(f"versions={sum(len(r.versions) for r in idx.files.values())}")
    print(f"best={dict(quality)} disk={dict(disk)}")
    print(f"skipped={dict(st.skipped)} unknown_shapes={dict(st.unknown_shapes)}")


if __name__ == "__main__":
    main()
