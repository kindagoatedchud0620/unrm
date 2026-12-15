"""The generator emits valid, deterministic JSONL whose shapes match docs/research/log-format.md."""

from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path
from typing import Any

import pytest

from tests.fixturegen import encode_cwd, sha256
from tests.fixtures.build import SCENARIOS, build

ENVELOPE = {
    "uuid",
    "parentUuid",
    "timestamp",
    "cwd",
    "sessionId",
    "version",
    "isSidechain",
    "gitBranch",
    "type",
    "entrypoint",
    "userType",
}
WRITE_TUR = {"type", "filePath", "content", "originalFile", "structuredPatch", "userModified"}
EDIT_TUR = {
    "filePath",
    "oldString",
    "newString",
    "originalFile",
    "structuredPatch",
    "userModified",
    "replaceAll",
}
READ_FILE = {"filePath", "content", "numLines", "startLine", "totalLines"}
HUNK = {"oldStart", "oldLines", "newStart", "newLines", "lines"}
BASH_TUR = {"stdout", "stderr", "interrupted", "isImage", "noOutputExpected"}
BACKUP = {"backupFileName", "version", "backupTime", "realParentDir"}
HASH16 = re.compile(r"[0-9a-f]{16}@v")
HASH16B = re.compile(rb"[0-9a-f]{16}@v")
ISO_Z = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
NO_SHAPE_SCENARIOS = {"huge_file"}  # skipped in the all-records walk only for speed


def transcripts(claude: Path) -> list[Path]:
    return sorted(p for p in (claude / "projects").rglob("*.jsonl") if p.name != "journal.jsonl")


def records(claude: Path) -> tuple[list[tuple[Path, dict[str, Any]]], int]:
    out, bad = [], 0
    for p in transcripts(claude):
        for line in p.read_text(encoding="utf-8").split("\n"):
            if not line:
                continue
            try:
                out.append((p, json.loads(line)))
            except json.JSONDecodeError:
                bad += 1
    return out, bad


@pytest.fixture(scope="module")
def all_trees(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    root = tmp_path_factory.mktemp("trees")
    return {n: build(n, root / n) for n in SCENARIOS if n not in NO_SHAPE_SCENARIOS}


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_valid_jsonl_and_expected(name: str, tmp_path: Path) -> None:
    t = build(name, tmp_path / "t")
    recs, bad = records(t.claude)
    assert bad == t.bad_lines
    assert recs
    doc = json.loads((t.root / "expected.json").read_text(encoding="utf-8"))
    assert doc["files"] or doc["must_not_appear"]
    for exp in doc["files"].values():
        assert exp["best_quality"] in ("exact", "partial", None)
        assert exp["disk"] in ("match", "changed", "missing", None)
        assert exp["removed_by"] in (None, "Bash rm", "Bash mv")
        if exp["best_quality"] == "exact" and not exp.get("unverified_shape"):
            assert re.fullmatch(r"[0-9a-f]{64}", exp["best_sha256"])
    for path, exp in doc["files"].items():  # disk status claims match the real temp disk
        if exp["disk"] == "missing" and path.startswith(str(t.root).replace("/private", "")):
            assert not Path(path).exists()


@pytest.mark.parametrize("name", ["bash_mv", "file_history", "subagent_layouts", "windows_path"])
def test_deterministic(name: str, tmp_path: Path) -> None:
    def snap(root: Path) -> list[tuple[str, bytes]]:
        build(name, root)
        out = []
        for p in sorted(root.rglob("*")):
            if p.is_file():
                # backup names hash the absolute path, which contains the temp root
                key = str(p.relative_to(root)).replace(encode_cwd(str(root)), "R")
                key = HASH16.sub("H@v", key)
                data = p.read_bytes()
                # the root as written raw, JSON-escaped (Windows backslashes) and as a posix key
                for r in (str(root), json.dumps(str(root))[1:-1], root.as_posix()):
                    for form in (r, r.replace("/private", "", 1)):
                        data = data.replace(form.encode(), b"R")
                out.append((key, HASH16B.sub(b"H@v", data)))
        return sorted(out)

    assert snap(tmp_path / "a") == snap(tmp_path / "b")


def test_envelope_and_types(all_trees: dict[str, Any]) -> None:
    for t in all_trees.values():
        recs, _ = records(t.claude)
        for path, r in recs:
            if r["type"] in ("assistant", "user", "attachment"):
                assert ENVELOPE - {"timestamp"} <= r.keys(), r.keys()  # see missing_timestamp
                assert r["isSidechain"] == ("subagents" in path.parts)
                if "timestamp" in r:
                    assert ISO_Z.match(r["timestamp"])
            if r["type"] in ("file-history-snapshot", "file-history-delta"):
                assert "sessionId" not in r and "cwd" not in r
        for p in transcripts(t.claude):
            if "subagents" not in p.parts:
                first = json.loads(p.read_text(encoding="utf-8").split("\n")[0])
                if "cwd" in first:
                    assert p.parent.name == encode_cwd(first["cwd"])


def test_tool_shapes(all_trees: dict[str, Any]) -> None:
    seen: set[str] = set()
    for t in all_trees.values():
        recs, _ = records(t.claude)
        tool_names: dict[str, str] = {}
        tool_ids: set[str] = set()
        for _, r in recs:
            if r["type"] == "assistant":
                for b in r["message"]["content"]:
                    tool_names[b["id"]] = b["name"]
                    tool_ids.add(b["id"])
        for _, r in recs:
            if r["type"] == "api-request-blob":
                assert set(r) == {"type", "hash", "message", "sessionId"}
                for b in r["message"]["content"]:
                    assert (b.get("id") or b.get("tool_use_id")) in tool_ids
                seen.add("blob")
            if r["type"] != "user":
                continue
            block = r["message"]["content"][0]
            name = tool_names[block["tool_use_id"]]
            assert block.get("is_error") is not False or name in ("Bash", "bash")
            tur = r.get("toolUseResult")
            if tur is None:
                assert r["isSidechain"] and r["version"] in ("2.1.326", "2.1.331")
                seen.add("no_tur")
                continue
            if isinstance(tur, str):
                assert block.get("is_error") is True or tur.startswith("<tool_use_error>")
                assert block["content"] == tur
                seen.add("error")
            elif name == "Write":
                assert set(tur) == WRITE_TUR and tur["type"] in ("create", "update")
                if tur["type"] == "create":
                    assert tur["originalFile"] is None and tur["structuredPatch"] == []
                seen.add("write_" + tur["type"])
            elif name == "Edit":
                assert set(tur) == EDIT_TUR
                for h in tur["structuredPatch"]:
                    assert set(h) == HUNK
                seen.add("edit_null" if tur["originalFile"] is None else "edit_str")
            elif name == "Read" and tur["type"] == "text":
                f = tur["file"]
                assert set(tur) == {"type", "file"} and set(f) == READ_FILE
                rebuilt = "\n".join(
                    f"{f['startLine'] + i}\t{x}" for i, x in enumerate(f["content"].split("\n"))
                )
                assert block["content"].startswith(rebuilt)
                seen.add("read_partial" if f["numLines"] < f["totalLines"] else "read_full")
            elif name == "Read":
                assert tur["type"] == "image" and block["content"][0]["type"] == "image"
                seen.add("read_image")
            elif name in ("Bash", "bash"):
                assert set(tur) >= BASH_TUR
                if "bashEditDiff" in tur:
                    for f in tur["bashEditDiff"]["files"]:
                        assert set(f) == {"filePath", "hunks"}
                    seen.add("bashEditDiff")
    assert {
        "blob",
        "no_tur",
        "error",
        "write_create",
        "write_update",
        "edit_null",
        "edit_str",
        "read_full",
        "read_partial",
        "read_image",
        "bashEditDiff",
    } <= seen


def test_file_history_shapes(all_trees: dict[str, Any]) -> None:
    t = all_trees["file_history"]
    recs, _ = records(t.claude)
    missing = 0
    for path, r in recs:
        if r["type"] == "file-history-snapshot":
            assert set(r) == {"type", "messageId", "snapshot", "isSnapshotUpdate"}
            entries = list(r["snapshot"]["trackedFileBackups"].items())
        elif r["type"] == "file-history-delta":
            assert set(r) == {
                "type",
                "messageId",
                "snapshotMessageId",
                "timestamp",
                "trackingPath",
                "backup",
            }
            entries = [(r["trackingPath"], r["backup"])]
        else:
            continue
        for key, b in entries:
            assert set(b) == BACKUP and not key.startswith("/")
            if b["backupFileName"] is None:
                continue
            ap = posixpath.join(b["realParentDir"], posixpath.basename(key))
            assert b["backupFileName"] == f"{sha256(ap)[:16]}@v{b['version']}"
            missing += not (t.file_history / path.stem / b["backupFileName"]).exists()
    assert missing == t.missing_blobs == 1


def test_sidecars_written(all_trees: dict[str, Any]) -> None:
    t = all_trees["subagent_layouts"]
    proj = t.claude / "projects"
    assert len(list(proj.rglob("subagents/agent-*.jsonl"))) == 1
    assert len(list(proj.rglob("subagents/workflows/wf-review/agent-*.jsonl"))) == 1
    assert len(list(proj.rglob("*.meta.json"))) == 2
    assert len(list(proj.rglob("journal.jsonl"))) == 1


def test_huge_file_size(fixture_tree: Any) -> None:
    t = fixture_tree("huge_file")
    assert max(p.stat().st_size for p in transcripts(t.claude)) > 10_000_000
