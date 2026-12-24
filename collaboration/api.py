"""Pure request/response helpers consumed by `ash_ui/server.py` for the
AI Collaboration Bridge.

This module NEVER imports from `ash_ui` or `http.server`; it is a completely
self-contained facade that the server calls to create `/api/collaboration/*`
endpoints. All auth, rate-limit and body-size decisions are delegated to the
server's existing mechanisms (_session_authorized, _take_api_limit) so there
is no duplication of the server's rate-limit buckets.

Exported symbols are pure functions that return data structures; the server
wires them into HTTP handlers.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from collaboration.protocol import (
    TaskStatus,
    MessageType,
    build_message,
    validate_envelope,
    canonical_json,
    redact_mapping,
    MessageType as _MT,
)
from collaboration.sage import issue_verdict, Verdict, Evidence
from collaboration.store import get_db
from collaboration.registry import agent_capability_view, is_gate_role
from core.security_audit import record_security_event  # type: ignore

# ---------------------------------------------------------------------------
# Request DTOs for /api/collaboration/*
# ---------------------------------------------------------------------------

@dataclass
class CreateTaskReq:
    """POST /api/collaboration/task body."""
    conversation_id: str
    sender_agent: str
    recipient_agent: str
    instructions: str
    expected_deliverables: List[str]
    evidence_refs: List[str]
    max_retries: int = 3
    is_gated: bool = False


@dataclass
class SendMessageReq:
    """POST /api/collaboration/message body."""
    task_id: str
    direction: str  # "out" | "in"
    msg_type: str  # MessageType value string
    payload: str  # already-redacted canonical JSON


@dataclass
class SubmitVerdictReq:
    """POST /api/collaboration/verdict body."""
    task_id: str
    author: str
    reviewer: str
    evidence: Dict[str, Any]  # pre-built Evidence.to_dict()
    verdict: str  # VERIFIED / PARTIALLY_VERIFIED / UNVERIFIED / FAILED


# ---------------------------------------------------------------------------
# Response DTOs
# ---------------------------------------------------------------------------

@dataclass
class CreateTaskRes:
    task_id: str
    status: TaskStatus
    message: str


@dataclass
class SendMessageRes:
    msg_id: int
    status: str


@dataclass
class SubmitVerdictRes:
    verdict: str
    task_id: str
    classified_at: str
    risks: List[str]
    corrective_actions: List[str]


# ---------------------------------------------------------------------------
# Helpers: DB + task state
# ---------------------------------------------------------------------------

_db = None


def _get_db():
    global _db
    if _db is None:
        from collaboration.store import get_db
        _db = get_db()
    return _db


def _task_status_from_str(s: str) -> TaskStatus:
    try:
        return TaskStatus(s)
    except ValueError:
        return TaskStatus.CREATED


# ---------------------------------------------------------------------------
# Endpoint helpers
# ---------------------------------------------------------------------------

def handle_create_task(req: CreateTaskReq, PROJECT_ROOT: str) -> CreateTaskRes:
    """POST /api/collaboration/task — create a new task and persist it.

    Auth/rate-limit/body-size are enforced by the server handler; this function
    only does the business logic.
    """
    db = _get_db()
    task_id = f"task_{int(time.time())}_{hash(req.conversation_id) % 10000:04d}"

    # Persist the task
    db.create_task(
        task_id=task_id,
        conversation_id=req.conversation_id,
        sender_agent=req.sender_agent,
        recipient_agent=req.recipient_agent,
        instructions=req.instructions,
        expected_deliverables=req.expected_deliverables,
        evidence_refs=req.evidence_refs,
        max_retries=req.max_retries,
        is_gated=req.is_gated,
    )

    # Initial status is CREATED; engine will transition as agents interact.
    db.update_status(task_id, TaskStatus.CREATED.value)

    # Audit event
    try:
        record_security_event("collab.task_created")
    except Exception:
        pass

    return CreateTaskRes(
        task_id=task_id,
        status=TaskStatus.CREATED,
        message="task created; initial state: CREATED",
    )


def handle_send_message(req: SendMessageReq, db) -> SendMessageRes:
    """POST /api/collaboration/message — persist a message in the archive.

    Auth/validation are checked by the server handler; this function only
    stores the message.
    """
    # Validate the envelope (must have required fields; payload already redacted)
    try:
        envelope = validate_envelope(
            json.loads(req.payload),
            allow_unknown=False,
        )
    except (json.JSONDecodeError, ValueError) as exc:
        # Bad payload; server will return 400. We re-raise as a sentinel.
        raise ValueError(f"invalid message envelope: {exc}") from exc

    # Persist
    msg_id = db.insert_message(
        task_id=req.task_id,
        direction=req.direction,
        sender=envelope.get("sender"),
        recipient=envelope.get("recipient"),
        msg_type=envelope.get("message_type"),
        payload_json=canonical_json(redact_mapping(envelope)),
    )

    # Audit
    try:
        record_security_event("collab.message_sent")
    except Exception:
        pass

    return SendMessageRes(
        msg_id=msg_id,
        status="ok",
    )


def handle_submit_verdict(req: SubmitVerdictReq) -> SubmitVerdictRes:
    """POST /api/collaboration/verdict — SAGE-independent verification.

    This calls the SAGE module to classify the task and persist the verdict.
    It enforces `author != reviewer` and that the reviewer has a gate_role.
    """
    from collaboration.sage import Evidence

    # Reconstruct Evidence from the dict
    evidence = Evidence(
        task_id=req.task_id,
        file_hashes=req.evidence.get("file_hashes", {}),
        test_results=req.evidence.get("test_results", {}),
        capability_checks=req.evidence.get("capability_checks", {}),
        permission_checks=req.evidence.get("permission_checks", {}),
        context_integrity=req.evidence.get("context_integrity", True),
    )

    # Call SAGE to classify
    classified, verdict_dict = issue_verdict(
        task_id=req.task_id,
        evidence=evidence,
        author=req.author,
        reviewer=req.reviewer,
        auto_verify=False,
    )

    # Persist risks/corrective actions via the DB (already done inside issue_verdict)
    db = _get_db()
    existing = db.get_verdict(req.task_id)
    if existing is None:
        # Already persisted by issue_verdict; just read back
        existing = verdict_dict

    return SubmitVerdictRes(
        verdict=classified.value,
        task_id=req.task_id,
        classified_at=verdict_dict.get("timestamp", ""),
        risks=existing.get("risks", []),
        corrective_actions=existing.get("corrective_actions", []),
    )


# ---------------------------------------------------------------------------
# Gateway execution helpers (for task implementation reports)
# ---------------------------------------------------------------------------

def gateway_read_file(PROJECT_ROOT: str, rel_path: str) -> ExecResult:
    """Read a file through the collaboration gateway (used by local-executor
    agents in completion reports)."""
    return read_file(PROJECT_ROOT, rel_path)


def gateway_list_files(PROJECT_ROOT: str) -> ExecResult:
    """List files at repo root through the collaboration gateway."""
    return list_files(PROJECT_ROOT)


def gateway_inspect_diff(PROJECT_ROOT: str, rel_path: str) -> ExecResult:
    """Inspect a git diff through the collaboration gateway."""
    from collaboration.gateway import execute as _execute
    from collaboration.gateway import Capability
    return _execute(
        Capability.INSPECT_DIFF,
        PROJECT_ROOT=PROJECT_ROOT,
        args={"{PATH}": rel_path},
    )


# ---------------------------------------------------------------------------
# Module init guard
# ---------------------------------------------------------------------------

# All functions are pure or delegate to the shared DB/sage/gateway singletons.
# No http.server, no socket management, no state mutation outside the DB.
# The server handler wires these into /api/collaboration/* routes with its
# own auth/rate-limit/body-size logic (see ash_ui/server.py patterns).
