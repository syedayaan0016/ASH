"""Permission classification and approval policy for MCP tool calls.

Reads run on their own. Anything that writes, publishes, pays or destroys
needs an explicit, per-step approval. Publishing, payments and deletion can
never be auto-approved.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from enum import Enum

from mcp_hub.security import redact_mapping


class PermissionLevel(str, Enum):
    READ = "read"
    WRITE = "write"
    PUBLISH = "publish"
    PAYMENT = "payment"
    DESTROY = "destroy"

    @property
    def rank(self) -> int:
        return _RANK[self]


_RANK = {
    PermissionLevel.READ: 0,
    PermissionLevel.WRITE: 1,
    PermissionLevel.PUBLISH: 2,
    PermissionLevel.PAYMENT: 3,
    PermissionLevel.DESTROY: 4,
}

_NEVER_AUTO = frozenset({
    PermissionLevel.PUBLISH, PermissionLevel.PAYMENT, PermissionLevel.DESTROY,
})

_KEYWORDS = (
    (PermissionLevel.DESTROY, (
        "delete", "remove", "trash", "wipe", "purge", "clear", "uninstall",
        "revoke", "drop", "reset", "destroy", "kill", "stop_all", "cancel_job",
    )),
    (PermissionLevel.PAYMENT, (
        "pay", "payment", "purchase", "checkout", "order", "subscribe", "billing",
        "razorpay", "stripe", "topup", "top_up", "credit_card", "buy",
    )),
    (PermissionLevel.PUBLISH, (
        "publish", "upload", "post", "send", "reply", "comment", "share", "tweet",
        "commit", "push", "deploy", "dispatch", "install", "sign", "rename",
        "set_enabled", "set_mode", "set_setting", "apply",
    )),
    (PermissionLevel.WRITE, (
        "create", "write", "update", "set", "edit", "add", "generate", "run",
        "execute", "open", "reload", "toggle", "configure", "move", "import",
        "download", "export", "save", "start", "resume", "answer", "approve",
        "reject", "resolve", "duplicate", "backup", "restore", "lock", "unlock",
    )),
    (PermissionLevel.READ, (
        "list", "get", "read", "status", "search", "find", "inspect", "analyze",
        "analyse", "audit", "check", "plan", "validate", "preview", "describe",
        "screenshot", "history", "doctor", "diagnostics", "help", "guide",
    )),
)


def classify_tool(name: str, description: str = "", *,
                  overrides: dict | None = None,
                  capability_permission: str | None = None) -> PermissionLevel:
    """Classify a tool's permission level conservatively.

    The tool *name* is authoritative; the description is only a fallback,
    because read-only tools often mention the writes they relate to.
    Unknown tools default to WRITE (approval required), never READ.
    """
    if overrides and name in overrides:
        try:
            return PermissionLevel(str(overrides[name]).lower())
        except ValueError:
            pass
    name_words = set(re.split(r"[^a-z0-9]+", name.lower()))
    name_words.discard("")
    matched = None
    for level, words in _KEYWORDS:
        if any(word in name_words for word in words):
            matched = level
            break
    if matched is None:
        lowered_description = description.lower()
        for level, words in _KEYWORDS:
            if any(word in lowered_description for word in words):
                matched = level
                break
    # Unknown tools are at least WRITE. A capability hint may raise that
    # level but never lower it: hints can come from a client-supplied plan,
    # so "permission": "read" must not turn a write into an auto-approved read.
    base = matched or PermissionLevel.WRITE
    if capability_permission:
        try:
            hint = PermissionLevel(str(capability_permission).lower())
        except ValueError:
            hint = None
        if hint is not None and hint.rank > base.rank:
            return hint
    return base


class ApprovalRequired(PermissionError):
    def __init__(self, request):
        super().__init__(
            f"approval required: {request.permission.value} on "
            f"{request.server}:{request.tool}"
        )
        self.request = request


class PermissionDenied(PermissionError):
    pass


@dataclass(frozen=True)
class ApprovalRequest:
    task_id: str
    step_id: str
    server: str
    tool: str
    permission: PermissionLevel
    reason: str = ""
    arguments: dict = field(default_factory=dict)
    requested_at: float = field(default_factory=time.time)

    @property
    def key(self) -> str:
        return f"{self.task_id}:{self.step_id}"

    def public_dict(self) -> dict:
        return {
            "key": self.key,
            "task_id": self.task_id,
            "step_id": self.step_id,
            "server": self.server,
            "tool": self.tool,
            "permission": self.permission.value,
            "reason": self.reason,
            "arguments": redact_mapping(self.arguments),
            "requested_at": self.requested_at,
        }


class PermissionPolicy:
    """Decides whether a step may run.

    ``approvals`` maps an ApprovalRequest key to True (approved) or False
    (denied). A missing key means "ask the user". Reads are automatic;
    ``auto_approve_write`` may be enabled explicitly for unattended runs.
    """

    def __init__(self, *, auto_approve_write: bool = False):
        self.auto_approve_write = bool(auto_approve_write)

    def requires_approval(self, level: PermissionLevel) -> bool:
        if level in _NEVER_AUTO:
            return True
        if level is PermissionLevel.WRITE:
            return not self.auto_approve_write
        return False

    def check(self, request: ApprovalRequest, approvals: dict | None = None) -> str:
        """Return 'auto' or 'approved'; raise when approval is missing/denied."""
        if not self.requires_approval(request.permission):
            return "auto"
        approvals = approvals or {}
        decision = approvals.get(request.key)
        if decision is True:
            return "approved"
        if decision is False:
            raise PermissionDenied(
                f"user denied {request.permission.value} on "
                f"{request.server}:{request.tool}"
            )
        raise ApprovalRequired(request)
