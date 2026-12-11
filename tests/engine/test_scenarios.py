"""Every fixture scenario's expected.json, checked against api.scan."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.fixturegen import canon, sha256
from tests.fixtures.build import SCENARIOS, build
from unrm.engine import api


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_scenario(name: str, tmp_path: Path) -> None:
    t = build(name, tmp_path / name)
    doc = json.loads((t.root / "expected.json").read_text(encoding="utf-8"))
    index = api.scan(t.claude)
    for path, exp in doc["files"].items():
        assert path in index.files, f"{path} not indexed; have {sorted(index.files)}"
        rec = index.files[path]
        best = rec.best
        if exp["best_quality"] is None:
            assert best is None, (path, best)
        else:
            assert best is not None, path
            assert best.quality.value == exp["best_quality"], path
            assert best.confirmed
        if exp["best_sha256"] is not None:
            assert best is not None
            data = api.content(rec, best)
            assert data is not None
            assert sha256(data) == exp["best_sha256"], (path, data[:200])
            assert best.sha256 == exp["best_sha256"]
            assert best.size == len(data)
        if exp["disk"] is not None:
            assert rec.disk.value == exp["disk"], path
        if exp["removed_by"] is not None:
            assert rec.removed_by is not None, path
            assert rec.removed_by.source.value == exp["removed_by"]
        last = rec.versions[-1]
        if "last_quality" in exp:
            assert last.quality.value == exp["last_quality"], (path, last)
        if "last_source" in exp:
            assert last.source.value == exp["last_source"], (path, last)
        if "last_confirmed" in exp:
            assert last.confirmed is exp["last_confirmed"]
        if "known_lines" in exp:
            assert best is not None
            assert [list(r) for r in best.known_lines] == exp["known_lines"]
        if "binary" in exp:
            assert rec.binary is exp["binary"]
        if "stale_by" in exp:
            got = rec.stale_by.source.value if rec.stale_by else None
            assert got == exp["stale_by"], (path, rec.stale_by)
        if "moved_to" in exp:
            assert rec.moved_to == canon(exp["moved_to"])
    for path in doc["must_not_appear"]:
        assert path not in index.files, path
    # every version of every file can be re-materialized consistently
    for rec in index.files.values():
        for v in rec.versions:
            data = api.content(rec, v)
            if v.quality in (api.Quality.EXACT, api.Quality.PARTIAL):
                assert data is not None and len(data) == v.size
            else:
                assert data is None
