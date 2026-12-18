"""Tests for core.assistant CLI configuration gating."""
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import core.assistant as ca


def test_conversation_history_uses_private_atomic_file(monkeypatch, tmp_path):
    memory_dir = tmp_path / "memory"
    monkeypatch.setattr(ca, "MEMORY", str(memory_dir / "chat.json"))
    memory_dir.mkdir(mode=0o700)
    ca.save_memory([{"role": "user", "content": "private"}])
    path = Path(ca.MEMORY)
    assert json.loads(path.read_text()) == [{"role": "user", "content": "private"}]
    assert os.stat(path).st_mode & 0o777 == 0o600
    assert not path.with_name(path.name + ".tmp").exists()


def test_conversation_clear_removes_backup_file(monkeypatch, tmp_path):
    memory_dir = tmp_path / "memory"
    monkeypatch.setattr(ca, "MEMORY", str(memory_dir / "chat.json"))
    memory_dir.mkdir(mode=0o700)
    path = Path(ca.MEMORY)
    path.write_text("[]")
    backup = Path(str(path) + ".backup")
    backup.write_text("[]")
    tmp = Path(str(path) + ".tmp")
    tmp.write_text("[]")
    assert ca.clear_conversation_history() is True
    assert not path.exists()
    assert not tmp.exists()
    assert not backup.exists()


def test_chat_records_privacy_safe_trace():
    class Provider:
        def is_available(self):
            return True

    class Router:
        providers = {"groq": Provider()}

        def status(self):
            return {"groq": {"available": True, "in_cooldown": False}}

    with patch("core.assistant.get_router", return_value=Router()), \
         patch("core.assistant.llm_chat", return_value="fine"):
        ca.chat("hello there")

    trace = ca.LAST_CONTEXT
    assert trace["input_chars"] == len("hello there")
    assert "history_messages" in trace
    assert "personal_memory_used" in trace
    assert "hello" not in json.dumps(trace)


def test_cli_config_status_configured():
    class P:
        def is_available(self):
            return True
    class R:
        providers = {"groq": P()}
    with patch("core.assistant.get_router", return_value=R()):
        configured, failed = ca._llm_configuration_status()
    assert configured is True
    assert failed is False


def test_cli_config_status_unconfigured():
    class P:
        def is_available(self):
            return False
    class R:
        providers = {"groq": P()}
    with patch("core.assistant.get_router", return_value=R()):
        configured, failed = ca._llm_configuration_status()
    assert configured is False
    assert failed is False


def test_cli_config_status_check_failure():
    class P:
        def is_available(self):
            raise RuntimeError("boom")
    class R:
        providers = {"groq": P()}
    with patch("core.assistant.get_router", return_value=R()):
        configured, failed = ca._llm_configuration_status()
    assert configured is False
    assert failed is True


def test_memory_status_reports_profile_error_instead_of_crashing():
    with patch("core.assistant.load_profile", side_effect=ValueError("invalid JSON")):
        result = ca.handle_memory_command("/memory")
    assert "Memory error" in result


def test_classify_provider_error_does_not_leak_secret():
    result = ca._classify_provider_error(Exception("token gsk_abc123 leaked"))
    assert "gsk_abc123" not in result
    assert result == "I'm having trouble reaching the AI service right now. Please try again."


def test_classify_provider_error_rate_limit():
    result = ca._classify_provider_error(Exception("rate limited (HTTP 429)"))
    assert "too many requests" in result
