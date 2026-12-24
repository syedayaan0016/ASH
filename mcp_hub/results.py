"""Result and artifact management for MCP workflows.

Artifacts are only recorded when they really exist on disk and stay inside an
allowed root. Saved task records are redacted and size-capped.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from mcp_hub.security import ensure_private_file, redact_mapping, safe_output_path

_PATH_RE = re.compile(r"(?<![\w:/])(?:/|~/)[^\s\"'`<>|]+")
_MAX_TEXT = 8000
_MAX_ARTIFACTS = 50

_ARTIFACT_KEYS = ("path", "file", "file_path", "output", "output_path", "url_path")


@dataclass
class Artifact:
    path: str
    server: str = ""
    tool: str = ""
    label: str = ""
    size: int = 0
    kind: str = "file"

    def public_dict(self) -> dict:
        return {"path": self.path, "server": self.server, "tool": self.tool,
                "label": self.label, "size": self.size, "kind": self.kind}


@dataclass
class TaskResult:
    task_id: str
    request: str
    state: str
    steps: list = field(default_factory=list)
    artifacts: list = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    finished_at: float = 0.0

    def public_dict(self) -> dict:
        return {
            "task_id": self.task_id, "request": self.request, "state": self.state,
            "steps": self.steps,
            "artifacts": [artifact.public_dict() for artifact in self.artifacts],
            "created_at": self.created_at, "finished_at": self.finished_at,
        }


def _iter_strings(value, depth=0):
    if depth > 6:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in list(value.items())[:100]:
            if str(key).lower() in _ARTIFACT_KEYS and isinstance(item, str):
                yield item
            yield from _iter_strings(item, depth + 1)
    elif isinstance(value, list):
        for item in value[:100]:
            yield from _iter_strings(item, depth + 1)


def extract_artifacts(tool_result, *, server: str, tool: str,
                      allowed_roots=()) -> list:
    """Find real files referenced by a tool result, confined to allowed roots."""
    roots = [Path(root).expanduser() for root in allowed_roots] or [Path.home()]
    found: dict = {}
    for text in _iter_strings(tool_result):
        for candidate in _PATH_RE.findall(text):
            candidate = candidate.rstrip(".,);:]")
            if len(candidate) > 400 or len(found) >= _MAX_ARTIFACTS:
                continue
            expanded = Path(os.path.expanduser(candidate))
            if not expanded.is_absolute():
                continue
            try:
                resolved = expanded.resolve()
            except OSError:
                continue
            if not resolved.is_file():
                continue
            inside = False
            for root in roots:
                try:
                    safe_output_path(root, resolved)
                    inside = True
                    break
                except ValueError:
                    continue
            if not inside or str(resolved) in found:
                continue
            try:
                size = resolved.stat().st_size
            except OSError:
                continue
            found[str(resolved)] = Artifact(
                path=str(resolved), server=server, tool=tool,
                label=resolved.name, size=size,
                kind=resolved.suffix.lstrip(".") or "file",
            )
    return list(found.values())


def _cap_text(text, limit: int = _MAX_TEXT) -> str:
    text = str(text)
    return text if len(text) <= limit else text[:limit] + "\n...[truncated]"


class ResultStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.index_path = self.directory / "history.jsonl"

    def save(self, result: TaskResult, *, raw_steps=None) -> Path:
        payload = result.public_dict()
        if raw_steps is not None:
            payload["step_details"] = redact_mapping(raw_steps)
        path = self.directory / f"{result.task_id}.json"
        temp = path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        ensure_private_file(temp)
        os.replace(temp, path)
        summary = {
            "task_id": result.task_id, "request": result.request[:200],
            "state": result.state, "finished_at": result.finished_at,
            "artifact_count": len(result.artifacts),
            "step_count": len(result.steps),
        }
        with self.index_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(summary, ensure_ascii=False) + "\n")
        ensure_private_file(self.index_path)
        return path

    def history(self, limit: int = 20) -> list:
        if not self.index_path.exists():
            return []
        entries = []
        for line in self.index_path.read_text(encoding="utf-8").splitlines()[-limit:]:
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return list(reversed(entries))

    def get(self, task_id: str) -> dict | None:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", str(task_id)):
            return None
        path = self.directory / f"{task_id}.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None


def tool_text(result) -> str:
    """Text of a tools/call result, capped for records."""
    if not isinstance(result, dict):
        return _cap_text(result)
    parts = []
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text", "")))
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    return _cap_text("\n".join(parts))
