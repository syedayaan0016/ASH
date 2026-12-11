"""Tests for planner prompt formatting."""
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import automation.ai_planner as ap


def test_draft_code_prompt_uses_real_newlines():
    captured = {}

    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return "def x(): pass"

    with patch.object(ap, "_llm_chat", side_effect=fake_chat):
        ap.draft_code("task title", "task description")

    user_prompt = captured["messages"][1]["content"]
    assert "\n" in user_prompt
    assert "\\n" not in user_prompt
