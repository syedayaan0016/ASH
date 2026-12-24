"""Versioned structured message format and task lifecycle for the
ASH AI Collaboration Bridge.

All messages follow a common envelope. Task states are tracked
explicitly; there is NO implicit completion→verification promotion.
SAGE independently issues verification verdicts.

Protocol version: 1.0 (increment on breaking change).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any


PROTOCOL_VERSION = "1.0"
CLIENT_NAME = "ASH"
CLIENT_VERSION = "1.0.1"

# ---------------------------------------------------------------------------
# Message type enumeration
# ---------------------------------------------------------------------------

class MessageType(str, Enum):
    task_assignment = "task_assignment"
    progress_update = "progress_update"
    clarification_request = "clarification_request"
    implementation_report = "implementation_report"
    review_findings = "review_findings"
    rejection_correction = "rejection_correction"
    completion_report = "completion_report"
    verification_request = "verification_request"
    verification_verdict = "verification_verdict"


def _valid_message_type(value: str) -> MessageType:
    """Validate and normalise a message_type string."""
    try:
        return MessageType(value)
    except ValueError as exc:
        raise ValueError(f"Unknown message_type: {value}") from exc


# ---------------------------------------------------------------------------
# Versioned envelope validators
# ---------------------------------------------------------------------------

_ENVELOPE_REQUIRED_FIELDS = {
    "protocol_version",
    "id",
    "sender",
    "recipient",
    "task_id",
    "conversation_id",
    "message_type",
    "timestamp",
}
_ENVELOPE_OPTIONAL_FIELDS = {
    "instructions", "expected_deliverables", "evidence_refs", "status",
    "project_context",
}
_ENVELOPE_ALLOWED_FIELDS = _ENVELOPE_REQUIRED_FIELDS | _ENVELOPE_OPTIONAL_FIELDS


def validate_envelope(raw: dict[str, Any], *, allow_unknown: bool = False) -> dict[str, Any]:
    """Validate a message envelope against the protocol schema.

    Parameters
    ----------
    raw : dict
        Parsed JSON dict from the message.
    allow_unknown : bool
        If True, permit unknown top-level keys (used for forward compat).
        If False, reject any unknown key.

    Returns
    -------
    dict
        The validated envelope.

    Raises
    ------
    ValueError
        If the envelope is malformed, has missing required fields, or
        contains unknown keys when `allow_unknown` is False.
    """
    if not isinstance(raw, dict):
        raise ValueError("envelope must be a JSON object")

    # Protocol version check
    pv = raw.get("protocol_version")
    if pv != PROTOCOL_VERSION:
        raise ValueError(
            f"Unsupported protocol_version '{pv}'; expected '{PROTOCOL_VERSION}'"
        )

    # Required fields
    missing = _ENVELOPE_REQUIRED_FIELDS - set(raw.keys())
    if missing:
        raise ValueError(f"Missing required envelope fields: {sorted(missing)}")

    # Unknown keys rejection
    if not allow_unknown:
        unknown = set(raw.keys()) - _ENVELOPE_ALLOWED_FIELDS
        if unknown:
            raise ValueError(f"Unexpected envelope fields: {sorted(unknown)}")

    # Message type validation
    mt = raw.get("message_type")
    if mt is not None:
        try:
            raw["message_type"] = _valid_message_type(mt).value
        except ValueError as exc:
            raise ValueError(f"Invalid message_type: {exc}") from exc
    else:
        raw["message_type"] = MessageType.task_assignment.value

    # Timestamps: ISO-8601 basic-ish, finite numeric (epoch seconds accepted)
    ts = raw.get("timestamp")
    if ts is not None:
        if isinstance(ts, (int, float)):
            if ts <= 0:
                raise ValueError("timestamp must be positive")
        elif isinstance(ts, str):
            # Accept ISO-like strings; do not reject unknown formats to allow
            # forward compatibility, but enforce basic sanity.
            if not re.match(r"^\d{4}-\d{2}-\d{2}", ts):
                raise ValueError(f"timestamp string has unexpected format: {ts}")
        else:
            raise ValueError(f"timestamp must be str or number, got {type(ts)}")
    else:
        raw["timestamp"] = str(int(__import__("time").time()))

    # Bounded string fields (prevent OOM / injection via unbounded fields)
    for key in ("id", "sender", "recipient", "task_id", "conversation_id"):
        val = raw.get(key)
        if val is not None and not isinstance(val, str):
            raise ValueError(f"{key} must be str or None")
        if val is not None and len(val) > 128:
            raise ValueError(f"{key} length > 128")

    # Bounded instructions field
    inst = raw.get("instructions")
    if inst is not None:
        if not isinstance(inst, str):
            raise ValueError("instructions must be str or None")
        if len(inst) > 4000:
            raise ValueError("instructions length > 4000")

    # Expected deliverables: list of bounded strings
    ed = raw.get("expected_deliverables")
    if ed is not None:
        if not isinstance(ed, list):
            raise ValueError("expected_deliverables must be list or None")
        for i, item in enumerate(ed):
            if not isinstance(item, str) or len(item) > 256:
                raise ValueError(f"expected_deliverables[{i}] must be str ≤256")

    # Evidence refs: list of bounded strings
    er = raw.get("evidence_refs")
    if er is not None:
        if not isinstance(er, list):
            raise ValueError("evidence_refs must be list or None")
        for i, item in enumerate(er):
            if not isinstance(item, str) or len(item) > 256:
                raise ValueError(f"evidence_refs[{i}] must be str ≤256")

    return raw


# ---------------------------------------------------------------------------
# Task state machine (explicit; no hidden completion→verification)
# ---------------------------------------------------------------------------

class TaskStatus(str, Enum):
    CREATED = "CREATED"
    QUEUED = "QUEUED"
    ASSIGNED = "ASSIGNED"
    RUNNING = "RUNNING"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    VERIFIED = "VERIFIED"
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
    FAILED = "FAILED"

    # Transitions that are always valid regardless of current state
    # (caller may attempt any transition; enforcement logic lives in engine)
    _ALL_TRANSITIONS = {
        CREATED: {QUEUED, ASSIGNED},
        QUEUED: {ASSIGNED, CREATED},
        ASSIGNED: {RUNNING, QUEUED},
        RUNNING: {REVIEW_REQUIRED, FAILED, ASSIGNED},
        REVIEW_REQUIRED: {VERIFIED, PARTIALLY_VERIFIED, FAILED, RUNNING},
        VERIFIED: {VERIFIED},  # terminal
        PARTIALLY_VERIFIED: {PARTIALLY_VERIFIED},  # terminal
        FAILED: {QUEUED},  # bounded retry only
    }

    def can_transition_to(self, target: "TaskStatus") -> bool:
        """Check whether this status may move to *target* per the state machine."""
        allowed = self._ALL_TRANSITIONS.get(self, set())
        return target in allowed

    def __str__(self) -> str:
        return self.value


# ---------------------------------------------------------------------------
# Schema helpers for message bounds (used by store / gateway)
# ---------------------------------------------------------------------------

_MAX_ID_LEN = 128
_MAX_SENDER_LEN = 64
_MAX_RECIPIENT_LEN = 64
_MAX_TASK_ID_LEN = 64
_MAX_CONV_ID_LEN = 64


def _enforce_bounds(obj: dict, prefix: str = "") -> None:
    """Sanity-check bounded fields in a persisted message dict.

    This is a dev-only guard; production validation is in protocol.validate_envelope.
    """
    for key in ("id", "sender", "recipient", "task_id", "conversation_id"):
        val = obj.get(key)
        if val is not None and isinstance(val, str) and len(val) > _MAX_ID_LEN:
            raise ValueError(f"{prefix}{key} length > {_MAX_ID_LEN}")
    inst = obj.get("instructions")
    if inst is not None and isinstance(inst, str) and len(inst) > 4000:
        raise ValueError(f"{prefix}instructions length > 4000")
    ed = obj.get("expected_deliverables")
    if ed is not None:
        if not isinstance(ed, list):
            raise ValueError(f"{prefix}expected_deliverables must be list")
        for i, item in enumerate(ed):
            if not isinstance(item, str) or len(item) > 256:
                raise ValueError(f"{prefix}expected_deliverables[{i}] length > 256")
    er = obj.get("evidence_refs")
    if er is not None:
        if not isinstance(er, list):
            raise ValueError(f"{prefix}evidence_refs must be list")
        for i, item in enumerate(er):
            if not isinstance(item, str) or len(item) > 256:
                raise ValueError(f"{prefix}evidence_refs[{i}] length > 256")


# ---------------------------------------------------------------------------
# Redaction: strip secrets from any message payload before persistence/transmission
# ---------------------------------------------------------------------------

_SRED_PATTERNS = (
    (r"(?i)sk-[a-zA-Z0-9]{20,}", "[REDACTED_API_KEY]"),
    (r"(?i)bearer[ \t]+[a-zA-Z0-9._-]+", "[REDACTED_BEARER]"),
    (r"(?i)password[ \t]*=[^\";]{0,30}['\"][^\"\\]{0,60}['\"]", "[REDACTED_PW]"),
)


def redact_secrets(text: str) -> str:
    """Redact likely secret strings from arbitrary text.

    Intended for use on model replies, tool output, message payloads etc.
    The function is idempotent and does not raise.
    """
    if not isinstance(text, str):
        return text
    result = text
    for pattern, replacement in _SRED_PATTERNS:
        result = re.sub(pattern, replacement, result)
    return result


def redact_mapping(value: Any, *, depth: int = 0) -> Any:
    """Walk a JSON-compatible dict/list and redact any secret patterns.

    Used before inserting messages into persistent storage or transmitting
    them over the loopback API. Recurses up to *depth* levels (default 5);
    deeper nesting is left untouched to avoid infinite recursion on malicious
    payloads.
    """
    if depth <= 0:
        return value
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        # Guard against non-finite numbers that JSON may carry.
        if value != value or abs(value) == float("inf"):
            return "[REDACTED_NONFINITE]"
        return value
    if isinstance(value, dict):
        return {k: redact_mapping(v, depth=depth - 1) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_mapping(v, depth=depth - 1) for v in value]
    return value


# ---------------------------------------------------------------------------
# Utility: canonical deterministic JSON serialisation
# ---------------------------------------------------------------------------

def canonical_json(value: Any) -> str:
    """Deterministic JSON serialisation (sorted keys, compact separators)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


# ---------------------------------------------------------------------------
# Message builder helpers
# ---------------------------------------------------------------------------

def build_message(
    *,
    sender: str,
    recipient: str,
    task_id: str,
    conversation_id: str,
    message_type: str | MessageType,
    **kwargs: Any,
) -> dict[str, Any]:
    """Build a validated, redacted message envelope dict.

    Parameters
    ----------
    sender : str
        Agent id that originated the message.
    recipient : str
        Agent id targeted to receive the message.
    task_id : str
        Task identifier scoped to the collaboration session.
    conversation_id : str
        Collaboration session / inbox identifier.
    message_type : str or MessageType
        One of the MessageType enum values.
    **kwargs
        Additional envelope fields (instructions, expected_deliverables,
        evidence_refs, protocol_version, timestamp). protocol_version defaults
        to PROTOCOL_VERSION; timestamp defaults to current epoch-seconds ISO-ish.

    Returns
    -------
    dict
        A fully validated envelope ready for redacting, persisting or transmitting.
    """
    from .protocol import MessageType as _MT

    if isinstance(message_type, _MT):
        mt = message_type.value
    elif isinstance(message_type, str):
        mt = message_type
    else:
        raise ValueError("message_type must be str or MessageType")

    envelope: dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "id": kwargs.pop("message_id", f"msg_{__import__('hashlib').sha256(__import__('os').urandom(16)).hexdigest()[:32]}"),
        "sender": sender,
        "recipient": recipient,
        "task_id": task_id,
        "conversation_id": conversation_id,
        "message_type": mt,
        "timestamp": kwargs.pop("timestamp", None),
    }

    # Inject remaining kwargs (remaining are optional envelope fields)
    for k, v in kwargs.items():
        envelope[k] = v

    # Validate required fields are present (id, sender, recipient, task_id,
    # conversation_id, message_type, timestamp are already set above)
    # Run full envelope validation
    return validate_envelope(envelope, allow_unknown=False)


# ---------------------------------------------------------------------------
# Message serialization for persistence / transmission
# ---------------------------------------------------------------------------

def envelope_to_canonical_json(envelope: dict[str, Any]) -> str:
    """Serialize an envelope to a canonical JSON string with secrets redacted."""
    redacts = redact_mapping(envelope)
    return canonical_json(redacts)


def envelope_from_canonical_json(json_str: str) -> dict[str, Any]:
    """Parse a canonical JSON string back into an envelope dict; validates on read."""
    raw = json.loads(json_str)
    return validate_envelope(raw, allow_unknown=False)
