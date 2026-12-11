"""Synthetic ~/.claude tree builder for unrm tests.

Record shapes follow docs/research/log-format.md. All content is invented.

    t = Tree(tmp_path)                     # .claude/{projects,file-history} and disk/
    s = t.session()                        # cwd defaults to tmp_path/disk/proj
    s.write("a.py", "print(1)\\n")
    s.edit("a.py", "1", "2", original=False)
    s.bash("rm a.py")
    t.expect(s.abs("a.py"), "exact", content="print(2)\\n", disk="missing", removed_by="Bash rm")
    t.finish()                             # writes the .jsonl files and tmp_path/expected.json

`t.files` is the generator's model of the real world (canonical path -> text). It is used to
fill originalFile / structuredPatch / Read output. Bash commands are not interpreted: pass
`effects=` so later Reads/Edits see the right text.
"""

from __future__ import annotations

import base64
import difflib
import hashlib
import json
import ntpath
import posixpath
import random
import re
import uuid as uuidlib
from datetime import datetime, timedelta, timezone
from pathlib import Path, PureWindowsPath
from typing import Any

OLD_SUBAGENT_VERSIONS = {"2.1.326", "2.1.331"}  # subagent files without toolUseResult
_WIN = re.compile(r"^[A-Za-z]:[\\/]")
_NO_TUR = object()


def dumps(rec: Any) -> str:
    """Compact JSON like JSON.stringify (no spaces, non-ASCII kept)."""
    return json.dumps(rec, ensure_ascii=False, separators=(",", ":"))


def encode_cwd(cwd: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def canon(path: str) -> str:
    """Expected canonical key, per design §2.4 (lexical normpath, /private aliases, C:/ form)."""
    if _WIN.match(path):
        return PureWindowsPath(path).as_posix()
    p = posixpath.normpath(path)
    for alias in ("/private/var", "/private/tmp", "/private/etc"):
        if p == alias or p.startswith(alias + "/"):
            return p[len("/private") :]
    return p


def sha256(data: str | bytes) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def hunks(old: str, new: str) -> list[dict[str, Any]]:
    """structuredPatch-style hunks over lines split on \\n."""
    a, b = old.split("\n"), new.split("\n")
    out = []
    for group in difflib.SequenceMatcher(None, a, b, autojunk=False).get_grouped_opcodes(3):
        i1, i2, j1, j2 = group[0][1], group[-1][2], group[0][3], group[-1][4]
        lines: list[str] = []
        for tag, a1, a2, b1, b2 in group:
            if tag == "equal":
                lines += [" " + x for x in a[a1:a2]]
            else:
                lines += ["-" + x for x in a[a1:a2]] + ["+" + x for x in b[b1:b2]]
        out.append(
            {
                "oldStart": i1 + 1,
                "oldLines": i2 - i1,
                "newStart": j1 + 1,
                "newLines": j2 - j1,
                "lines": lines,
            }
        )
    return out


class Tree:
    def __init__(self, root: Path, seed: int = 0, default_cwd: str | None = None) -> None:
        self.root = Path(root)
        self.claude = self.root / ".claude"
        self.projects = self.claude / "projects"
        self.file_history = self.claude / "file-history"
        self.disk = self.root / "disk"
        for d in (self.projects, self.file_history, self.disk / "proj"):
            d.mkdir(parents=True, exist_ok=True)
        self.default_cwd = default_cwd or str(self.disk / "proj")
        self.rng = random.Random(seed)
        self.clock = datetime(2026, 11, 20, 9, 0, 0, tzinfo=timezone.utc)
        self.files: dict[str, str | None] = {}
        self.sessions: list[Session] = []
        self.expected: dict[str, dict[str, Any]] = {}
        self.must_not_appear: set[str] = set()
        self.bad_lines = 0  # lines deliberately not valid JSON
        self.missing_blobs = 0
        self._fh_version: dict[tuple[str, str], int] = {}

    # ids and time ---------------------------------------------------------
    def uuid(self) -> str:
        return str(uuidlib.UUID(int=self.rng.getrandbits(128), version=4))

    def token(self, prefix: str, n: int = 24) -> str:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz0123456789"
        return prefix + "".join(self.rng.choice(alphabet) for _ in range(n))

    def now(self) -> str:
        self.clock += timedelta(seconds=2, milliseconds=self.rng.randint(0, 999))
        return self.clock.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    # building -------------------------------------------------------------
    def session(
        self,
        cwd: str | None = None,
        version: str = "2.1.337",
        session_id: str | None = None,
        git_branch: str = "main",
        resume_from: Session | None = None,
    ) -> Session:
        cwd = cwd or self.default_cwd
        sid = session_id or self.uuid()
        s = Session(
            self, self.projects / encode_cwd(cwd) / f"{sid}.jsonl", cwd, version, sid, git_branch
        )
        if resume_from is not None:  # resumed/forked sessions copy history byte-for-byte
            s.lines = list(resume_from.lines)
            s.parent = resume_from.parent
        self.sessions.append(s)
        return s

    def disk_file(self, path: str, content: str | bytes, world: bool = True) -> str:
        """Create a real file (path absolute, or relative to tree.disk). Returns its path."""
        p = Path(path) if path.startswith("/") else self.disk / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content.encode() if isinstance(content, str) else content)
        if world and isinstance(content, str):
            self.files[canon(str(p))] = content
        return str(p)

    def expect(
        self,
        path: str,
        best_quality: str | None,
        content: str | bytes | None = None,
        disk: str | None = None,
        removed_by: str | None = None,
        **extra: Any,
    ) -> None:
        """best_quality: exact|partial|None. disk: match|changed|missing|None (None = don't check).

        removed_by is a Source value ("Bash rm", "Bash mv"). Extra keys used by scenarios:
        last_quality, last_source, last_confirmed, known_lines, binary, moved_to, stale_by, hostile,
        unverified_shape, note.
        """
        self.expected[canon(path)] = {
            "best_quality": best_quality,
            "best_sha256": None if content is None else sha256(content),
            "disk": disk,
            "removed_by": removed_by,
            **extra,
        }

    def absent(self, path: str) -> None:
        """This path must not show up in the index at all."""
        self.must_not_appear.add(canon(path))

    def finish(self) -> Tree:
        for s in self.sessions:
            s.path.parent.mkdir(parents=True, exist_ok=True)
            body = "\n".join(s.lines) + ("" if s.truncated else "\n")
            s.path.write_bytes(body.encode("utf-8"))
        doc = {"files": self.expected, "must_not_appear": sorted(self.must_not_appear)}
        (self.root / "expected.json").write_text(
            json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return self


class Session:
    def __init__(
        self,
        tree: Tree,
        path: Path,
        cwd: str,
        version: str,
        session_id: str,
        git_branch: str,
        sidechain: bool = False,
        agent_id: str | None = None,
    ) -> None:
        self.t = tree
        self.path = path
        self.cwd = cwd
        self.version = version
        self.session_id = session_id
        self.git_branch = git_branch
        self.sidechain = sidechain
        self.agent_id = agent_id
        self.has_tur = not (sidechain and version in OLD_SUBAGENT_VERSIONS)
        self.lines: list[str] = []
        self.parent: str | None = None
        self.truncated = False
        self.last: tuple[dict[str, Any], dict[str, Any]] | None = None

    # helpers --------------------------------------------------------------
    def abs(self, p: str) -> str:
        """Absolute path as Claude Code would resolve it (lexical join, not normalized)."""
        if p.startswith("/") or _WIN.match(p):
            return p
        return ntpath.join(self.cwd, p) if _WIN.match(self.cwd) else posixpath.join(self.cwd, p)

    def _env(self, type_: str, message: Any, **extra: Any) -> dict[str, Any]:
        u = self.t.uuid()
        rec: dict[str, Any] = {
            "parentUuid": self.parent,
            "isSidechain": self.sidechain,
            "userType": "external",
            "entrypoint": "cli",
            "cwd": self.cwd,
            "sessionId": self.session_id,
            "version": self.version,
            "gitBranch": self.git_branch,
        }
        if self.agent_id:
            rec["agentId"] = self.agent_id
        rec.update(type=type_, message=message, uuid=u, timestamp=self.t.now(), **extra)
        self.parent = u
        return rec

    def _tool(
        self,
        name: str,
        inp: dict[str, Any],
        content: Any,
        tur: Any = _NO_TUR,
        is_error: bool | None = None,
        ts: bool = True,
        result: bool = True,
    ) -> str:
        """Emit assistant tool_use + user tool_result. result=False: no tool_result (R3)."""
        tid = self.t.token("toolu_01")
        a = self._env(
            "assistant",
            {
                "id": self.t.token("msg_01"),
                "type": "message",
                "role": "assistant",
                "model": "claude-fixture-1",
                "content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}],
                "stop_reason": "tool_use",
            },
            requestId=self.t.token("req_"),
        )
        block: dict[str, Any] = {"tool_use_id": tid, "type": "tool_result", "content": content}
        if is_error is not None:
            block["is_error"] = is_error
        extra = {"toolUseResult": tur} if tur is not _NO_TUR and self.has_tur else {}
        u = self._env("user", {"role": "user", "content": [block]}, **extra)
        if not ts:
            del a["timestamp"], u["timestamp"]
        self.lines += [dumps(a), dumps(u)] if result else [dumps(a)]
        self.last = (a, u)
        return tid

    def _err(self, name: str, inp: dict[str, Any], error: str, is_error: bool, ts: bool) -> str:
        # errors: content and toolUseResult are both the plain string
        return self._tool(name, inp, error, error, True if is_error else None, ts)

    # file tools -----------------------------------------------------------
    def write(
        self,
        path: str,
        content: str,
        *,
        original: bool = True,
        error: str | None = None,
        is_error: bool = True,
        legacy: bool = False,
        ts: bool = True,
        result: bool = True,
    ) -> str:
        """Write. legacy=True uses the malformed {path, file_text} input (2.1.319/2.1.326)."""
        ap = self.abs(path)
        inp = (
            {"path": path, "file_text": content}
            if legacy
            else {"file_path": path, "content": content}
        )
        if error is not None:
            return self._err("Write", inp, error, is_error, ts)
        before = self.t.files.get(canon(ap))
        tur = {
            "type": "create" if before is None else "update",
            "filePath": ap,
            "content": content,
            "structuredPatch": [] if before is None else hunks(before, content),
            "originalFile": before if original else None,
            "userModified": False,
        }
        msg = (
            f"File created successfully at: {ap}"
            if before is None
            else f"The file {ap} has been updated successfully."
        )
        self.t.files[canon(ap)] = content
        return self._tool("Write", inp, msg, tur, ts=ts, result=result)

    def edit(
        self,
        path: str,
        old: str,
        new: str,
        *,
        replace_all: bool = False,
        original: bool = True,
        before: str | None = None,
        error: str | None = None,
        is_error: bool = True,
        ts: bool = True,
        user_modified: str | None = None,
        result: bool = True,
    ) -> str:
        """Edit. before= sets the real file text first (an unlogged outside change).

        user_modified=<text>: the user changed the proposed new_string to <text> before it was
        applied; toolUseResult keeps the model's strings, userModified=true, and only
        structuredPatch reflects what really landed (design R2).
        """
        ap = self.abs(path)
        inp = {"file_path": path, "old_string": old, "new_string": new, "replace_all": replace_all}
        if error is not None:
            return self._err("Edit", inp, error, is_error, ts)
        if before is not None:
            self.t.files[canon(ap)] = before
        cur = self.t.files.get(canon(ap))
        if cur is None or old not in cur:
            raise ValueError(f"fixture bug: old_string not in world text of {ap}")
        landed = new if user_modified is None else user_modified
        after = cur.replace(old, landed) if replace_all else cur.replace(old, landed, 1)
        tur = {
            "filePath": ap,
            "oldString": old,
            "newString": new,
            "originalFile": cur if original else None,
            "structuredPatch": hunks(cur, after),
            "userModified": user_modified is not None,
            "replaceAll": replace_all,
        }
        self.t.files[canon(ap)] = after
        msg = f"The file {ap} has been updated successfully."
        return self._tool("Edit", inp, msg, tur, ts=ts, result=result)

    def multi_edit(self, path: str, edits: list[tuple[str, str]], original: bool = True) -> str:
        """MultiEdit. Shape unverified: no MultiEdit call exists in the surveyed logs."""
        ap = self.abs(path)
        cur = self.t.files[canon(ap)]
        assert cur is not None
        after = cur
        for old, new in edits:
            assert old in after, "fixture bug"
            after = after.replace(old, new, 1)
        es = [{"old_string": o, "new_string": n, "replace_all": False} for o, n in edits]
        tur = {
            "filePath": ap,
            "edits": es,
            "originalFileContents": cur if original else None,
            "structuredPatch": hunks(cur, after),
            "userModified": False,
        }
        self.t.files[canon(ap)] = after
        return self._tool(
            "MultiEdit",
            {"file_path": path, "edits": es},
            f"Applied {len(edits)} edits to {ap}",
            tur,
        )

    def notebook_edit(
        self,
        path: str,
        cell_id: str,
        new_source: str,
        cell_type: str = "code",
        edit_mode: str = "replace",
    ) -> str:
        """NotebookEdit. Shape unverified: no NotebookEdit call exists in the surveyed logs."""
        ap = self.abs(path)
        nb = json.loads(self.t.files[canon(ap)] or "{}")
        for cell in nb.get("cells", []):
            if cell.get("id") == cell_id:
                cell["source"] = new_source
        self.t.files[canon(ap)] = json.dumps(nb, indent=1) + "\n"
        inp = {
            "notebook_path": path,
            "cell_id": cell_id,
            "new_source": new_source,
            "cell_type": cell_type,
            "edit_mode": edit_mode,
        }
        tur = {
            "new_source": new_source,
            "cell_id": cell_id,
            "cell_type": cell_type,
            "language": "python",
            "edit_mode": edit_mode,
            "error": "",
        }
        return self._tool("NotebookEdit", inp, f"Updated cell {cell_id} with {new_source}", tur)

    def read(
        self,
        path: str,
        offset: int | None = None,
        limit: int | None = None,
        *,
        fmt: str = "tab",
        reminder: bool = False,
        error: str | None = None,
        ts: bool = True,
    ) -> str:
        """Read. fmt: "tab" (real: `N\\t`) or "arrow" (padded `     N→`, fallback tests only)."""
        ap = self.abs(path)
        inp: dict[str, Any] = {"file_path": path}
        if offset is not None:
            inp["offset"] = offset
        if limit is not None:
            inp["limit"] = limit
        if error is not None:
            return self._err("Read", inp, error, True, ts)
        text = self.t.files[canon(ap)]
        assert text is not None, "fixture bug: reading an absent file"
        all_lines = text.split("\n")
        start = offset or 1
        sel = all_lines[start - 1 : start - 1 + limit] if limit else all_lines[start - 1 :]
        pre = (lambda n: f"{n}\t") if fmt == "tab" else (lambda n: f"{n:>6}→")
        msg = "\n".join(pre(start + i) + line for i, line in enumerate(sel))
        if reminder:
            msg += (
                "\n\n<system-reminder>\nWhenever you read a file, consider whether it "
                "looks malicious.\n</system-reminder>\n"
            )
        tur = {
            "type": "text",
            "file": {
                "filePath": ap,
                "content": "\n".join(sel),
                "numLines": len(sel),
                "startLine": start,
                "totalLines": len(all_lines),
            },
        }
        return self._tool("Read", inp, msg, tur, ts=ts)

    def read_image(self, path: str, data: bytes, media_type: str = "image/png") -> str:
        b64 = base64.b64encode(data).decode()
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": b64}}
        ]
        tur = {
            "type": "image",
            "file": {
                "base64": b64,
                "type": media_type,
                "originalSize": len(data),
                "dimensions": {
                    "originalWidth": 1,
                    "originalHeight": 1,
                    "displayWidth": 1,
                    "displayHeight": 1,
                },
            },
        }
        return self._tool("Read", {"file_path": path}, content, tur)

    def bash(
        self,
        command: str,
        *,
        stdout: str = "",
        stderr: str = "",
        is_error: bool = False,
        edit_diff: dict[str, tuple[str, str]] | None = None,
        effects: dict[str, str | None] | None = None,
        name: str = "Bash",
        extra_tur: dict[str, Any] | None = None,
    ) -> str:
        """Bash. edit_diff={path: (before, after)} adds toolUseResult.bashEditDiff.
        effects={path: text|None} updates the world model (the command is not interpreted)."""
        for p, text in (effects or {}).items():
            self.t.files[canon(self.abs(p))] = text
        inp = {"command": command, "description": "fixture command"}
        if is_error:
            err = f"Error: Exit code 1\n{stderr}"
            return self._tool(name, inp, err, err, True)
        tur: dict[str, Any] = {
            "stdout": stdout,
            "stderr": stderr,
            "interrupted": False,
            "isImage": False,
            "noOutputExpected": not stdout,
        }
        if edit_diff:
            tur["bashEditDiff"] = {
                "files": [
                    {"filePath": self.abs(p), "hunks": hunks(b, a)}
                    for p, (b, a) in edit_diff.items()
                ],
                "moreFiles": 0,
            }
        tur.update(extra_tur or {})
        return self._tool(name, inp, stdout or "(Bash completed with no output)", tur, False)

    # file-history ---------------------------------------------------------
    def _fh_key(self, ap: str) -> str:
        return ap[len(self.cwd) + 1 :] if ap.startswith(self.cwd + "/") else ap

    def _backup(self, ap: str, content: str | None, ts: str, blob: bool) -> dict[str, Any]:
        k = (self.session_id, ap)
        v = self.t._fh_version[k] = self.t._fh_version.get(k, 0) + 1
        name = None if content is None else f"{sha256(ap)[:16]}@v{v}"
        if name and content is not None:
            if blob:
                d = self.t.file_history / self.session_id
                d.mkdir(parents=True, exist_ok=True)
                (d / name).write_bytes(content.encode())
            else:
                self.t.missing_blobs += 1
        return {
            "backupFileName": name,
            "version": v,
            "backupTime": ts,
            "realParentDir": posixpath.dirname(ap),
        }

    def snapshot(self, files: dict[str, str | None], missing_blob: tuple[str, ...] = ()) -> str:
        """file-history-snapshot. None content = backupFileName null (file did not exist)."""
        mid, ts = self.t.uuid(), self.t.now()
        backups = {
            self._fh_key(self.abs(p)): self._backup(self.abs(p), c, ts, p not in missing_blob)
            for p, c in files.items()
        }
        self.lines.append(
            dumps(
                {
                    "type": "file-history-snapshot",
                    "messageId": mid,
                    "snapshot": {"messageId": mid, "trackedFileBackups": backups, "timestamp": ts},
                    "isSnapshotUpdate": False,
                }
            )
        )
        return mid

    def delta(self, path: str, content: str | None, snapshot_message_id: str) -> None:
        ap, ts = self.abs(path), self.t.now()
        self.lines.append(
            dumps(
                {
                    "type": "file-history-delta",
                    "messageId": self.t.uuid(),
                    "snapshotMessageId": snapshot_message_id,
                    "timestamp": ts,
                    "trackingPath": self._fh_key(ap),
                    "backup": self._backup(ap, content, ts, True),
                }
            )
        )

    # other records --------------------------------------------------------
    def api_blob(self) -> None:
        """api-request-blob records repeating the last tool_use and tool_result (no timestamp)."""
        assert self.last is not None
        for rec in self.last:
            msg = {"role": rec["message"]["role"], "content": rec["message"]["content"]}
            self.lines.append(
                dumps(
                    {
                        "type": "api-request-blob",
                        "hash": sha256(dumps(msg)),
                        "message": msg,
                        "sessionId": self.session_id,
                    }
                )
            )

    def attachment(self, attachment: dict[str, Any]) -> None:
        """Enveloped `attachment` record, e.g. {"type": "edited_text_file", ...}."""
        rec = self._env("attachment", None, attachment=attachment)
        del rec["message"]  # attachment records carry `attachment`, not `message`
        self.lines.append(dumps(rec))

    def raw(self, rec: dict[str, Any]) -> None:
        self.lines.append(dumps(rec))

    def garbage(self, text: str) -> None:
        self.lines.append(text)
        self.t.bad_lines += 1

    def truncate_last(self, frac: float = 0.5) -> None:
        """Cut the last line short with no trailing newline (a live session mid-write)."""
        self.lines[-1] = self.lines[-1][: int(len(self.lines[-1]) * frac)]
        self.truncated = True
        self.t.bad_lines += 1

    def subagent(
        self,
        agent_id: str | None = None,
        *,
        layout: str = "subagents",
        workflow: str = "wf-1",
        version: str | None = None,
        meta: bool = True,
    ) -> Session:
        """Sidechain transcript. layout: "subagents" or "workflow" (subagents/workflows/<x>/)."""
        aid = agent_id or self.t.token("", 16).lower()
        tid = self._tool(
            "Agent",
            {"description": "fixture task", "prompt": "do it", "subagent_type": "general-purpose"},
            [{"type": "text", "text": "done"}],
            {"status": "completed"},
        )
        d = self.path.parent / self.session_id / "subagents"
        if layout == "workflow":
            d = d / "workflows" / workflow
        s = Session(
            self.t,
            d / f"agent-{aid}.jsonl",
            self.cwd,
            version or self.version,
            self.session_id,
            self.git_branch,
            sidechain=True,
            agent_id=aid,
        )
        if meta:
            d.mkdir(parents=True, exist_ok=True)
            (d / f"agent-{aid}.meta.json").write_text(
                dumps(
                    {
                        "agentType": "general-purpose",
                        "description": "fixture task",
                        "model": "claude-fixture-1",
                        "toolUseId": tid,
                        "spawnDepth": 1,
                        "finished": True,
                    }
                )
            )
        self.t.sessions.append(s)
        return s

    def decoy_journal(self, path: str) -> None:
        """journal.jsonl next to this transcript holding a Write that must be ignored."""
        decoy = Session(
            self.t,
            self.path.parent / "journal.jsonl",
            self.cwd,
            self.version,
            self.session_id,
            self.git_branch,
            self.sidechain,
            self.agent_id,
        )
        saved = dict(self.t.files)
        decoy.write(path, "decoy: must not be indexed\n")
        self.t.files = saved
        decoy.path.parent.mkdir(parents=True, exist_ok=True)
        decoy.path.write_text("\n".join(decoy.lines) + "\n", encoding="utf-8")
        self.t.absent(self.abs(path))
