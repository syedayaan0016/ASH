"""Minimal local security-action audit log; deliberately excludes user data."""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_LOG_PATH = _PROJECT_ROOT / "automation" / "logs" / "security.jsonl"
_EVENT_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
_LOCK = threading.Lock()


def record_security_event(event: str, outcome: str = "success") -> None:
    """Append a fixed-shape event without payloads, prompts, or identifiers."""
    if not isinstance(event, str) or not _EVENT_RE.fullmatch(event):
        raise ValueError("Invalid security audit event name.")
    if outcome not in {"success", "denied", "failed"}:
        raise ValueError("Invalid security audit outcome.")
    entry = {
        "at": datetime.now(timezone.utc).isoformat(),
        "event": event,
        "outcome": outcome,
    }
    encoded = (json.dumps(entry, separators=(",", ":")) + "\n").encode("utf-8")
    _LOG_PATH.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(_LOG_PATH.parent, 0o700)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    with _LOCK:
        descriptor = os.open(_LOG_PATH, flags, 0o600)
        try:
            os.fchmod(descriptor, 0o600)
            os.write(descriptor, encoded)
        finally:
            os.close(descriptor)
