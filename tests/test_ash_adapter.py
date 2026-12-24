"""Handoff records of the ASH runtime adapter: path containment and roundtrip."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import adapters.ash as ash_adapter


def test_handoff_path_rejects_traversal(tmp_path, monkeypatch):
    monkeypatch.setattr(ash_adapter, "STATE_DIR", tmp_path / "state")
    for bad in ("../../escape", "a/b", "", "..", "x" * 81, "a\\b"):
        with pytest.raises(ValueError):
            ash_adapter.handoff_path(bad)
    good = ash_adapter.handoff_path("task-1_ok.v2")
    assert good.parent == tmp_path / "state"
    assert good.name == "handoff-task-1_ok.v2.json"


def test_handoff_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(ash_adapter, "STATE_DIR", tmp_path / "state")
    record = ash_adapter.HandoffRecord(task_id="task-9", objective="finish ASH")
    path = ash_adapter.save_handoff(record)
    assert Path(path).is_file()
    loaded = ash_adapter.load_handoff("task-9")
    assert loaded is not None and loaded.objective == "finish ASH"
    assert "task-9" in [item["task_id"] for item in ash_adapter.list_handovers()]
