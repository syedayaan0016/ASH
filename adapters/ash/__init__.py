"""ASH runtime adapter for the shared specialist registry.

Registers shared specialists with ASH's internal agent/runtime surface without
modifying the canonical workforce registry. Read-only: it exposes a unified
view and a handoff-record helper; it never writes ASH config or calls a model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from shared.agents import SharedRegistry

STATE_DIR = Path(__file__).resolve().parents[2] / "automation" / "state" / "shared"


@dataclass
class HandoffRecord:
    """Structured, searchable handoff record between agents/tasks.

    Never includes credentials, keys, or tokens.
    """

    task_id: str
    objective: str
    relevant_files: list = field(default_factory=list)
    completed_work: str = ""
    findings: str = ""
    test_evidence: str = ""
    outstanding_tasks: list = field(default_factory=list)
    required_permissions: list = field(default_factory=list)
    next_recommended_action: str = ""
    created_by: str = ""
    created_at: float = 0.0

    def to_dict(self):
        return {
            "task_id": self.task_id,
            "objective": self.objective,
            "relevant_files": list(self.relevant_files),
            "completed_work": self.completed_work,
            "findings": self.findings,
            "test_evidence": self.test_evidence,
            "outstanding_tasks": list(self.outstanding_tasks),
            "required_permissions": list(self.required_permissions),
            "next_recommended_action": self.next_recommended_action,
            "created_by": self.created_by,
            "created_at": self.created_at or __import__("time").time(),
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            task_id=str(data.get("task_id", "")),
            objective=str(data.get("objective", "")),
            relevant_files=list(data.get("relevant_files") or []),
            completed_work=str(data.get("completed_work", "")),
            findings=str(data.get("findings", "")),
            test_evidence=str(data.get("test_evidence", "")),
            outstanding_tasks=list(data.get("outstanding_tasks") or []),
            required_permissions=list(data.get("required_permissions") or []),
            next_recommended_action=str(data.get("next_recommended_action", "")),
            created_by=str(data.get("created_by", "")),
            created_at=float(data.get("created_at") or 0),
        )


def unified_registry() -> SharedRegistry:
    """Return the unified specialist registry (workforce + shared)."""
    return SharedRegistry.load()


_TASK_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")


def handoff_path(task_id: str) -> Path:
    """Location for a handoff record (under ASH automation state, 0600).

    ``task_id`` becomes part of a file name, so it is validated first: a
    value like ``../../x`` must never escape the state directory.
    """
    value = str(task_id or "")
    if not _TASK_ID_RE.fullmatch(value) or ".." in value:
        raise ValueError(
            "task_id must match [A-Za-z0-9][A-Za-z0-9_.-]{0,79} and not contain '..'"
        )
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    return STATE_DIR / f"handoff-{value}.json"


def save_handoff(record: HandoffRecord) -> str:
    import json
    import os

    path = handoff_path(record.task_id)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(record.to_dict(), indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    return str(path)


def load_handoff(task_id: str) -> HandoffRecord | None:
    import json

    path = handoff_path(task_id)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return HandoffRecord.from_dict(data)


def list_handovers() -> list:
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    result = []
    for path in sorted(STATE_DIR.glob("handoff-*.json")):
        record = load_handoff(path.stem.split("-", 1)[1])
        if record:
            result.append(record.to_dict())
    return result

__all__ = [
    "STATE_DIR",
    "HandoffRecord",
    "handoff_path",
    "list_handovers",
    "load_handoff",
    "save_handoff",
    "unified_registry",
]
