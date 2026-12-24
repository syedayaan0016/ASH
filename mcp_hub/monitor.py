"""Live execution monitor: task state, event timeline and cancellation."""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum

from mcp_hub.security import redact_mapping

MAX_EVENTS_PER_TASK = 500
# Finished tasks are kept for the UI's history, but the map is bounded so a
# long-running server does not grow without limit. Active tasks are never
# evicted, even above the cap.
MAX_TASKS = 200
_TERMINAL_STATES = frozenset({"completed", "partial", "failed", "cancelled"})


class TaskState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class Event:
    ts: float
    kind: str
    message: str
    step_id: str = ""
    data: dict = field(default_factory=dict)

    def public_dict(self) -> dict:
        return {"ts": self.ts, "kind": self.kind, "message": self.message,
                "step_id": self.step_id, "data": redact_mapping(self.data)}


@dataclass
class TaskRecord:
    id: str
    request: str
    state: TaskState = TaskState.PENDING
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    events: list = field(default_factory=list)
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    metadata: dict = field(default_factory=dict)

    def public_dict(self, *, events: bool = False) -> dict:
        data = {
            "id": self.id, "request": self.request, "state": self.state.value,
            "created_at": self.created_at, "updated_at": self.updated_at,
            "cancelled": self.cancel.is_set(),
            "metadata": redact_mapping(self.metadata),
        }
        if events:
            data["events"] = [event.public_dict() for event in self.events]
        return data


class ExecutionMonitor:
    def __init__(self):
        self._tasks: dict = {}
        self._lock = threading.RLock()

    def _evict_finished(self) -> None:
        excess = len(self._tasks) - MAX_TASKS + 1
        if excess <= 0:
            return
        finished = sorted(
            (record for record in self._tasks.values()
             if record.state.value in _TERMINAL_STATES),
            key=lambda record: record.updated_at,
        )
        for record in finished[:excess]:
            self._tasks.pop(record.id, None)

    def create(self, request: str, *, task_id: str | None = None, metadata=None) -> TaskRecord:
        with self._lock:
            self._evict_finished()
            identifier = task_id or f"mcp-{uuid.uuid4().hex[:12]}"
            if identifier in self._tasks:
                raise ValueError("task id already exists")
            record = TaskRecord(id=identifier, request=str(request)[:2000],
                                metadata=dict(metadata or {}))
            self._tasks[identifier] = record
            return record

    def get(self, task_id: str) -> TaskRecord:
        with self._lock:
            if task_id not in self._tasks:
                raise KeyError(f"unknown task: {task_id}")
            return self._tasks[task_id]

    def list(self) -> list:
        with self._lock:
            return [record for record in
                    sorted(self._tasks.values(), key=lambda item: item.created_at, reverse=True)]

    def update(self, task_id: str, state: TaskState | None = None, **metadata) -> None:
        with self._lock:
            record = self.get(task_id)
            if state is not None:
                record.state = state
            record.metadata.update(metadata)
            record.updated_at = time.time()

    def event(self, task_id: str, kind: str, message: str, *,
              step_id: str = "", **data) -> None:
        with self._lock:
            record = self.get(task_id)
            if len(record.events) >= MAX_EVENTS_PER_TASK:
                record.events = record.events[-MAX_EVENTS_PER_TASK // 2:]
            record.events.append(Event(
                ts=time.time(), kind=str(kind)[:40], message=str(message)[:500],
                step_id=str(step_id)[:64], data=data,
            ))
            record.updated_at = time.time()

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            record = self.get(task_id)
            record.cancel.set()
            self.event(task_id, "cancel", "cancellation requested")
            return True

    def is_cancelled(self, task_id: str) -> bool:
        return self.get(task_id).cancel.is_set()

    def snapshot(self, task_id: str, *, events: bool = True) -> dict:
        with self._lock:
            return self.get(task_id).public_dict(events=events)
