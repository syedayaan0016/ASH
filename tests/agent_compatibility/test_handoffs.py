"""Tests for structured agent handoff records (Phase 6)."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from adapters.ash import (
    HandoffRecord,
    handoff_path,
    list_handovers,
    load_handoff,
    save_handoff,
)

_SECRET_RE = re.compile(
    r"(sk-(ant|proj|or|oai)[A-Za-z0-9]{8,}"
    r"|ghp_[A-Za-z0-9]{10,}"
    r"|github_pat_[A-Za-z0-9_]{10,}"
    r"|xoxb-[A-Za-z0-9-]{10,}"
    r"|AIza[A-Za-z0-9_-]{20,}"
    r"|\\$\{[A-Za-z_][A-Za-z0-9_]*\}"
    r"|(authorization|api_key|bearer)\s*[:=]\s*\S)",
    re.IGNORECASE,
)


def has_secret(text):
    return bool(_SECRET_RE.search(text))


@pytest.fixture
def temp_state(monkeypatch, tmp_path):
    state = tmp_path / "state" / "shared"
    monkeypatch.setattr("adapters.ash.STATE_DIR", state)
    return state


def test_handoff_record_roundtrip(temp_state):
    record = HandoffRecord(
        task_id="task-1",
        objective="Implement SQLite cache",
        relevant_files=[
            "shared/agents/database.json",
            "core/token_optimizer/tracker.py",
        ],
        completed_work="Designed cache schema",
        findings="WAL mode recommended",
        test_evidence="pytest tests/test_cache.py 12 passed",
        outstanding_tasks=["Add migration"],
        required_permissions=["write"],
        next_recommended_action="Run SAGE review",
        created_by="titan",
    )
    path = save_handoff(record)
    assert Path(path).exists()
    loaded = load_handoff("task-1")
    assert loaded is not None
    assert loaded.objective == "Implement SQLite cache"
    assert loaded.test_evidence == "pytest tests/test_cache.py 12 passed"
    assert loaded.created_by == "titan"


def test_handoff_roundtrip_via_dict(temp_state):
    record = HandoffRecord(task_id="task-2", objective="Configure provider")
    data = record.to_dict()
    restored = HandoffRecord.from_dict(data)
    assert restored.task_id == "task-2"
    assert restored.objective == "Configure provider"


def test_handoff_persisted_file_is_secret_free(temp_state):
    record = HandoffRecord(
        task_id="task-3",
        objective="Configure provider",
        completed_work="No secrets recorded",
        required_permissions=["write"],
    )
    save_handoff(record)
    text = handoff_path("task-3").read_text(encoding="utf-8")
    assert not has_secret(text)


def test_list_handovers(temp_state):
    save_handoff(HandoffRecord(task_id="task-a", objective="a"))
    save_handoff(HandoffRecord(task_id="task-b", objective="b"))
    items = list_handovers()
    ids = {item["task_id"] for item in items}
    assert {"task-a", "task-b"} <= ids
