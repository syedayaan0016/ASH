"""Mocked tests for ASH 0.2.1 unified AI infrastructure. No API credits used."""
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import core.assistant as ca
import core.memory as cm
import core.personality as personality
import automation.ai_planner as ap
import automation.llm_providers as lp

# Isolate cooldown state from the real repository.
_cd_tmp = tempfile.mkdtemp()
import providers.llm as _pl
_pl.COOLDOWN_FILE = Path(_cd_tmp) / "llm_cooldowns.json"
lp.COOLDOWN_FILE = _pl.COOLDOWN_FILE


@pytest.fixture(autouse=True)
def _dummy_provider_key(monkeypatch):
    """Make the suite hermetic: chat() needs one configured provider key.

    No real request is made (llm_chat is mocked in every test). Tests that
    assert the unconfigured message patch the router or clear the keys
    themselves, which still takes precedence.
    """
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")


# ---------- helpers ----------
def _setup_dirs(tmp_path):
    mem_dir = tmp_path / "memory"
    cfg_dir = tmp_path / "config"
    mem_dir.mkdir()
    cfg_dir.mkdir()
    mem_file = mem_dir / "chat.json"
    prof_file = mem_dir / "profile.json"
    ident_file = cfg_dir / "identity.json"
    ident_file.write_text(json.dumps({"name": "ASH", "personality": "p", "languages": ["English"]}))
    return mem_file, prof_file, ident_file


# ---------- Router tests ----------
def test_router_no_providers_available():
    # empty router
    r = lp.LLMRouter(priority=["groq"], providers=[])
    # providers dict empty
    r.providers = {}
    with pytest.raises(lp.ProviderError):
        r.chat([{"role": "user", "content": "hi"}])


def test_router_fallback_on_failure():
    p1 = MagicMock(name="p1")
    p1.is_available.return_value = True
    p1.chat.side_effect = Exception("boom")
    p2 = MagicMock(name="p2")
    p2.is_available.return_value = True
    p2.chat.return_value = "ok from p2"
    router = lp.LLMRouter(priority=["p1", "p2"], providers=[p1, p2])
    # fix names
    router.providers = {"p1": p1, "p2": p2}
    out = router.chat([{"role": "user", "content": "hi"}])
    assert out == "ok from p2"
    assert p1.chat.called and p2.chat.called


def test_router_explicit_provider():
    p1 = MagicMock(); p1.is_available.return_value = True; p1.chat.return_value = "from p1"
    p2 = MagicMock(); p2.is_available.return_value = True; p2.chat.return_value = "from p2"
    router = lp.LLMRouter(priority=["p1", "p2"], providers=[p1, p2])
    router.providers = {"p1": p1, "p2": p2}
    out = router.chat([{"role": "user", "content": "hi"}], provider="p2")
    assert out == "from p2"
    assert not p1.chat.called


def test_router_cooldown_skip():
    p1 = MagicMock(); p1.is_available.return_value = True; p1.chat.side_effect = Exception("rate limited (HTTP 429).")
    p2 = MagicMock(); p2.is_available.return_value = True; p2.chat.return_value = "ok"
    router = lp.LLMRouter(priority=["p1", "p2"], providers=[p1, p2])
    router.providers = {"p1": p1, "p2": p2}
    # first call cools down p1
    router.chat([{"role": "user", "content": "hi"}])
    p1.chat.reset_mock(); p2.chat.reset_mock()
    p2.chat.return_value = "ok2"
    router.chat([{"role": "user", "content": "hi2"}])
    assert not p1.chat.called  # cooled down -> skipped
    assert p2.chat.called


def test_sanitize_redacts():
    assert "[REDACTED]" in lp.sanitize_error(Exception("token gsk_abc123 leaked"))
    assert "gsk_abc123" not in lp.sanitize_error(Exception("token gsk_abc123 leaked"))
    assert "sk-xyz" not in lp.sanitize_error(Exception("key sk-xyz"))
    assert "Bearer tok" not in lp.sanitize_error(Exception("Bearer tok123"))
    assert len(lp.sanitize_error(Exception("a" * 1000))) <= 500


# ---------- Assistant tests ----------
def test_assistant_success_saves_memory(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    with patch("core.assistant.llm_chat", return_value="Hello there"):
        r = ca.chat("hi")
    assert r == "Hello there"
    assert ca.LAST_CONTEXT["estimated_prompt_tokens"] > 0
    msgs = json.loads(mem_file.read_text())
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user" and msgs[1]["content"] == "Hello there"


def test_chat_ai_used_true_on_success(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    ca.LAST_CONTEXT.clear()
    with patch("core.assistant.llm_chat", return_value="Hello there"):
        r = ca.chat("hi")
    assert r == "Hello there"
    assert ca.LAST_CONTEXT["ai_used"] is True


def test_chat_ai_used_false_on_provider_failure(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    ca.LAST_CONTEXT.clear()
    with patch("core.assistant.llm_chat", side_effect=Exception("request timeout")):
        r = ca.chat("hi")
    assert "try again" in r.lower()
    assert ca.LAST_CONTEXT["ai_used"] is False


def test_chat_ai_used_false_when_no_provider_configured(tmp_path, monkeypatch):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    ca.LAST_CONTEXT.clear()
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("PERPLEXITY_API_KEY", "")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    # Empty keys: no provider reports available, no exceptions raised.
    r = ca.chat("hi")
    assert "isn't configured" in r
    # No AI provider was consulted for this turn.
    assert ca.LAST_CONTEXT.get("ai_used") is False


def test_personality_applies_without_restart(tmp_path, monkeypatch):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    path = tmp_path / "personality.json"
    monkeypatch.setenv("ASH_PERSONALITY_FILE", str(path))
    personality.save_personality({
        "mode": "direct", "tone": "concise", "profanity_permitted": False,
        "custom_instructions": "",
    })

    captured = {}

    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return "ok"

    with patch("core.assistant.llm_chat", side_effect=fake_chat):
        assert ca.chat("hello") == "ok"

    assert "Mode: direct" in captured["messages"][0]["content"]
    assert ca.LAST_CONTEXT["personality_mode"] == "direct"


def test_assistant_survives_malformed_context_budget(tmp_path, monkeypatch):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    monkeypatch.setenv("ASH_CONTEXT_BUDGET", "junk")
    with patch("core.assistant.llm_chat", return_value="still here"):
        assert ca.chat("hello") == "still here"


def test_assistant_compacts_long_history_into_system_prompt(tmp_path, monkeypatch):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    history = [
        {"role": "user", "content": "old question"},
        {"role": "assistant", "content": "old answer"},
        {"role": "user", "content": "newest question"},
        {"role": "assistant", "content": "newest answer"},
    ]
    mem_file.write_text(json.dumps(history))

    def fake_compact(messages, max_tokens=None):
        return {
            "messages": messages[-2:],
            "summary": "- User asked: old question | Reply began: old answer",
            "dropped_exchanges": 1,
            "estimated_tokens_before": 900,
            "estimated_tokens_after": 400,
        }

    monkeypatch.setattr(ca, "compact_history", fake_compact)
    captured = {}

    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return "ok"

    with patch("core.assistant.llm_chat", side_effect=fake_chat):
        assert ca.chat("what did we decide?") == "ok"

    system = captured["messages"][0]
    assert system["role"] == "system"
    assert "EARLIER CONVERSATION (compressed summary" in system["content"]
    assert "old question" in system["content"]
    # Only the messages kept by compaction are forwarded.
    assert [m["content"] for m in captured["messages"][1:-1]] == [
        "newest question", "newest answer",
    ]
    assert ca.LAST_CONTEXT["compaction_dropped"] == 1
    assert ca.LAST_CONTEXT["compaction_tokens_before"] == 900
    assert ca.LAST_CONTEXT["compaction_tokens_after"] == 400


def test_assistant_failure_no_save(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    # seed
    mem_file.write_text(json.dumps([{"role": "user", "content": "old"}]))
    before = mem_file.read_text()
    with patch("core.assistant.llm_chat", side_effect=Exception("rate limited (HTTP 429)")):
        r = ca.chat("hi2")
    assert "too many requests" in r
    assert mem_file.read_text() == before


def test_assistant_empty_response_no_save(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    with patch("core.assistant.llm_chat", return_value=""):
        r = ca.chat("hi")
    assert "empty response" in r


def test_assistant_no_api_key_message(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file

    class FakeProv:
        def is_available(self): return False

    class FakeRouter:
        providers = {"groq": FakeProv()}

    with patch("core.assistant.get_router", return_value=FakeRouter()):
        r = ca.chat("hi")
    assert r == "My API key isn't configured yet."


def test_assistant_rate_limit_message(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    with patch("core.assistant.llm_chat", side_effect=Exception("rate limited (HTTP 429)")):
        r = ca.chat("hi")
    assert "too many requests" in r


def test_assistant_timeout_message(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    with patch("core.assistant.llm_chat", side_effect=Exception("request timeout")):
        r = ca.chat("hi")
    assert r == "That took too long! Let's try again."


def test_assistant_connection_message(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    with patch("core.assistant.llm_chat", side_effect=Exception("network error: x")):
        r = ca.chat("hi")
    assert r == "Connection problem. Please try again."


def test_assistant_unexpected_response_message(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    with patch("core.assistant.llm_chat", side_effect=Exception("no choices returned")):
        r = ca.chat("hi")
    assert r == "I received an unexpected response. Let's try again."


def test_assistant_success_exact_message(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    with patch("core.assistant.llm_chat", return_value="EXACT"):
        r = ca.chat("hi")
    assert r == "EXACT"


def test_assistant_personal_memory_in_prompt(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    # enable memory with item
    prof_file.write_text(json.dumps({"version": 1, "enabled": True, "items": [{"id": "aaaaaaaa", "category": "general", "content": "likes tea"}]}))
    captured = {}
    def fake_chat(msgs, **kw):
        captured["msgs"] = msgs
        return "ok"
    with patch("core.assistant.llm_chat", side_effect=fake_chat):
        ca.chat("hi")
    sys_prompt = captured["msgs"][0]["content"]
    assert "USER-APPROVED PERSONAL MEMORY" in sys_prompt
    assert "likes tea" in sys_prompt


def test_assistant_voice_context_in_prompt(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    captured = {}
    def fake_chat(msgs, **kw):
        captured["msgs"] = msgs
        return "ok"
    with patch("core.assistant.llm_chat", side_effect=fake_chat):
        ca.chat("hi", input_mode="voice")
    sys_prompt = captured["msgs"][0]["content"]
    assert "VOICE INPUT UNDERSTANDING" in sys_prompt


def test_assistant_system_prompt_exact(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    captured = {}
    def fake_chat(msgs, **kw):
        captured["msgs"] = msgs
        return "ok"
    with patch("core.assistant.llm_chat", side_effect=fake_chat):
        ca.chat("hi")
    sys_prompt = captured["msgs"][0]["content"]
    assert sys_prompt.startswith(ca.SYSTEM.strip()[:40]) or ca.SYSTEM.strip()[:40] in sys_prompt
    assert "CONVERSATIONAL INTELLIGENCE" in sys_prompt


def test_assistant_no_duplicate_memory_read(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file
    with patch("core.assistant.load_memory", wraps=ca.load_memory) as lm:
        with patch("core.assistant.llm_chat", return_value="ok"):
            ca.chat("hi")
        assert lm.call_count == 1


def test_assistant_empty_input():
    r = ca.chat("   ")
    assert r == "I didn't catch that. Could you say it again?"


# ---------- AI planner tests ----------
def test_ask_llm_uses_router_default():
    with patch("automation.ai_planner._llm_chat", return_value="ok") as m:
        ap.ask_llm("plan")
        assert m.call_args.kwargs.get("provider") is None


def test_ask_groq_explicit_groq():
    with patch("automation.ai_planner._llm_chat", return_value="ok") as m:
        ap.ask_groq("plan")
        assert m.call_args.kwargs.get("provider") == "groq"


def test_ask_groq_delegates():
    with patch("automation.ai_planner._llm_chat", return_value="ok"):
        assert ap.ask_groq("p") == "ok".strip() or ap.ask_groq("p") == "ok"


def test_draft_code_uses_ask_llm():
    with patch("automation.ai_planner._llm_chat", return_value="def x(): pass") as m:
        code = ap.draft_code("t", "d")
        assert m.call_count == 1
        assert "def x" in code


def test_ask_llm_sanitizes():
    with patch("automation.ai_planner._llm_chat", side_effect=Exception("secret gsk_abc123")):
        try:
            ap.ask_llm("p")
        except RuntimeError as e:
            assert "gsk_abc123" not in str(e)
            assert "[REDACTED]" in str(e)


def test_plan_task_json_parse():
    plan = '[{"title":"T","description":"D","filename":"automation/proposals/x.py"}]'
    with patch("automation.ai_planner._llm_chat", return_value=plan):
        steps = ap.plan_task("title", "desc")
    assert isinstance(steps, list) and len(steps) == 1
    assert steps[0]["title"] == "T"
    assert steps[0]["filename"] == "automation/proposals/x.py"


def test_plan_task_fallback():
    with patch("automation.ai_planner._llm_chat", return_value="not json"):
        steps = ap.plan_task("title", "desc")
    assert isinstance(steps, list) and len(steps) == 1
    assert steps[0]["title"] == "title"


def test_ask_llm_empty_prompt():
    with pytest.raises(ValueError):
        ap.ask_llm("   ")


# ---------- Imports ----------
def test_import_core_assistant_other_cwd():
    import importlib
    # ensure importable from tmp cwd already via sys.path
    import core.assistant as m
    assert hasattr(m, "chat")


def test_no_circular_import():
    import core.assistant
    import automation.llm_providers
    assert True


# ---------- Voice compat ----------
def test_voice_imports():
    from core.voice import speak, listen, clean_for_speech
    import core.assistant
    assert callable(core.assistant.chat)


# ---------- Autopilot ----------
def test_autopilot_run_cycle_mocked(tmp_path):
    import automation.autopilot as au
    fake_proposal = {"status": "proposal_created", "path": "automation/proposals/x.py", "size_bytes": 10, "executed": False}
    fake_result = {"task_id": "t1", "proposal": fake_proposal, "requires_approval": True, "executed": False}
    with patch("automation.autopilot.draft_code", return_value="def ash_status(): return 'ASH_READY'"):
        with patch("automation.autopilot.prepare_code_change", return_value=fake_result):
            with patch("automation.task_manager.update_task", return_value={"id": "t1", "status": "awaiting_approval"}):
                with patch("automation.task_manager.load_tasks", return_value=[{"id": "t1", "status": "pending"}]):
                    res = au.run_cycle("t", "d", "automation/proposals/x.py")
                    print("autopilot result:", res)
                    assert res["status"] in ("awaiting_approval", "blocked")


# ---------- Availability detection (correction) ----------
def test_assistant_availability_exception_not_missing_key(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file

    class BoomProv:
        def is_available(self):
            raise RuntimeError("unexpected check failure")

    class FakeRouter:
        providers = {"groq": BoomProv()}

    with patch("core.assistant.get_router", return_value=FakeRouter()):
        with patch("core.assistant.llm_chat", return_value="OK"):
            r = ca.chat("hi")
    assert r == "OK"


def test_assistant_availability_exception_with_router_failure(tmp_path):
    mem_file, prof_file, ident_file = _setup_dirs(tmp_path)
    ca.MEMORY = str(mem_file)
    ca.IDENTITY_FILE = str(ident_file)
    cm.PROFILE_FILE = prof_file

    class BoomProv:
        def is_available(self):
            raise RuntimeError("unexpected check failure")

    class FakeRouter:
        providers = {"groq": BoomProv()}

    with patch("core.assistant.get_router", return_value=FakeRouter()):
        with patch("core.assistant.llm_chat", side_effect=Exception("network error: x")):
            r = ca.chat("hi")
    assert r == "Connection problem. Please try again."


# ---------- Shared provider layer (0.3.2) ----------
def test_providers_llm_importable():
    import providers.llm as pl
    assert hasattr(pl, "chat") and hasattr(pl, "sanitize_error")


def test_core_assistant_uses_providers_not_automation():
    import core.assistant as ca
    # llm_chat should be providers.llm.chat
    import providers.llm as pl
    assert ca.llm_chat is pl.chat


def test_shim_parity():
    import automation.llm_providers as shim
    import providers.llm as pl
    for name in ["chat", "ProviderError", "sanitize_error", "get_router",
                 "available_providers", "normalize_code", "extract_json",
                 "provider_status", "LLMRouter", "classify_error",
                 "classify_provider_error", "error_type", "diagnose_error"]:
        assert getattr(shim, name) is getattr(pl, name), name
