"""Tests for /memory commands exposed by the assistant CLI."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import core.assistant as ca
import core.memory as cm


def test_memory_update_command_changes_existing_item(tmp_path):
    cm.PROFILE_FILE = tmp_path / "memory" / "profile.json"
    cm.set_memory_enabled(True)
    item = cm.add_memory("old text", "general")

    result = ca.handle_memory_command(
        f"/memory update {item['id']} new text"
    )

    assert result == "Memory updated."
    saved = cm.list_memories()
    assert len(saved) == 1
    assert saved[0]["content"] == "new text"


def test_memory_update_command_reports_missing_id(tmp_path):
    cm.PROFILE_FILE = tmp_path / "memory" / "profile.json"
    cm.set_memory_enabled(True)

    result = ca.handle_memory_command("/memory update deadbeef new text")

    assert result == "Memory ID not found."


def test_memory_update_command_validates_usage():
    result = ca.handle_memory_command("/memory update abc")
    assert result.startswith("Usage:")


def test_memory_list_uses_real_newlines(tmp_path):
    cm.PROFILE_FILE = tmp_path / "memory" / "profile.json"
    cm.set_memory_enabled(True)
    cm.add_memory("first", "general")
    cm.add_memory("second", "general")

    result = ca.handle_memory_command("/memory list")

    assert "\n" in result
    assert "\\n" not in result
