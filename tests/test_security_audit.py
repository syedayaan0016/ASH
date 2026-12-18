"""Local security audit log tests: fixed shape, validation, owner-only perms."""
import json
import os
import stat
from datetime import datetime

import pytest

from core import security_audit


@pytest.fixture
def isolated_log(tmp_path, monkeypatch):
    target = tmp_path / "logs" / "security.jsonl"
    monkeypatch.setattr(security_audit, "_LOG_PATH", target)
    return target


def test_records_fixed_shape(isolated_log):
    security_audit.record_security_event("payment.verified")
    entry = json.loads(isolated_log.read_text(encoding="utf-8").strip())
    assert set(entry) == {"at", "event", "outcome"}
    assert entry["event"] == "payment.verified"
    assert entry["outcome"] == "success"
    datetime.fromisoformat(entry["at"])  # parseable timestamp


def test_rejects_invalid_event_and_outcome(isolated_log):
    for bad in ("", "Bad Name", "x", "9event", "event with space"):
        with pytest.raises(ValueError):
            security_audit.record_security_event(bad)
    with pytest.raises(ValueError):
        security_audit.record_security_event("memory.command", outcome="unknown")
    assert not isolated_log.exists()


def test_records_denied_and_failed_outcomes(isolated_log):
    security_audit.record_security_event("proposal.decision", "denied")
    security_audit.record_security_event("image.generated", "failed")
    entries = [json.loads(line) for line in isolated_log.read_text(encoding="utf-8").splitlines()]
    assert [e["outcome"] for e in entries] == ["denied", "failed"]


def test_log_and_directory_are_owner_only(isolated_log):
    security_audit.record_security_event("task.created")
    log_mode = stat.S_IMODE(os.stat(isolated_log).st_mode)
    dir_mode = stat.S_IMODE(os.stat(isolated_log.parent).st_mode)
    assert log_mode == 0o600
    assert dir_mode == 0o700


def test_appends_without_truncating(isolated_log):
    security_audit.record_security_event("memory.command")
    security_audit.record_security_event("conversation.cleared")
    lines = isolated_log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert [json.loads(line)["event"] for line in lines] == [
        "memory.command", "conversation.cleared",
    ]
