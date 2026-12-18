"""Tests for the hybrid router: priority order, local fallback, 429 cooldown."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import providers.llm as pl
import providers.quota as pq


def test_default_priority_order():
    assert pl.DEFAULT_PRIORITY[:6] == [
        "gemini", "groq", "cloudflare-workers-ai", "openrouter",
        "sambanova", "ollama",
    ]


def _fake_provider(name, result=None, error=None):
    p = MagicMock()
    p.name = name
    p.is_available.return_value = True
    if error is not None:
        p.chat.side_effect = error
    else:
        p.chat.return_value = result
    return p


def test_local_fallback_used_when_cloud_fails():
    gemini = _fake_provider("gemini", error=Exception("boom"))
    ollama = _fake_provider("ollama", result="local-ok")
    router = pl.LLMRouter(priority=["gemini", "ollama"], providers=[gemini, ollama])
    router.providers = {"gemini": gemini, "ollama": ollama}
    assert router.chat([{"role": "user", "content": "hi"}]) == "local-ok"


def test_offline_error_when_everything_fails():
    gemini = _fake_provider("gemini", error=Exception("boom"))
    router = pl.LLMRouter(priority=["gemini"], providers=[gemini])
    router.providers = {"gemini": gemini}
    try:
        router.chat([{"role": "user", "content": "hi"}])
    except pl.ProviderError as error:
        assert "All providers failed" in str(error)
    else:
        raise AssertionError("expected ProviderError")


def test_429_sets_cooldown_and_records_quota(monkeypatch, tmp_path):
    import providers.llm as llmmod

    class FakeResponse:
        status_code = 429
        headers = {"Retry-After": "7"}

        def json(self):
            return {}

    monkeypatch.setattr(llmmod.requests, "request",
                        lambda *a, **k: FakeResponse())
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "quota.json"))
    with pytest.raises(pl.ProviderError, match="rate limited"):
        llmmod._request_with_retry(
            "POST", "http://127.0.0.1:1", provider_id="groq"
        )
    manager = pq.QuotaManager(path=tmp_path / "quota.json")
    usage = manager.usage("groq")
    assert usage["rate_limit_responses"] == 1
    assert manager.cooldown_remaining("groq") > 0


def test_router_records_success_in_quota(monkeypatch, tmp_path):
    p1 = _fake_provider("p1", result="ok")
    router = pl.LLMRouter(priority=["p1"], providers=[p1])
    router.providers = {"p1": p1}
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "quota.json"))
    assert router.chat([{"role": "user", "content": "hi"}]) == "ok"
    manager = pq.QuotaManager(path=tmp_path / "quota.json")
    assert manager.usage("p1")["requests"] == 1


import pytest  # noqa: E402


def test_local_only_mode_restricts_available(monkeypatch):
    monkeypatch.setenv("ASH_LOCAL_ONLY", "1")
    cloud = _fake_provider("gemini", result="x")
    ollama = _fake_provider("ollama", result="y")
    ollama.privacy = "local"
    router = pl.LLMRouter(priority=["gemini", "ollama"], providers=[cloud, ollama])
    router.providers = {"gemini": cloud, "ollama": ollama}
    assert router.available() == ["ollama"]


def test_zero_paid_mode_drops_paid_providers(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_ZERO_PAID_MODE", "1")
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "quota.json"))
    paid = _fake_provider("openai", result="paid-ok")
    free = _fake_provider("groq", result="free-ok")
    router = pl.LLMRouter(priority=["openai", "groq"], providers=[paid, free])
    router.providers = {"openai": paid, "groq": free}
    assert router.available() == ["groq"]
    assert router.chat([{"role": "user", "content": "hi"}]) == "free-ok"


def test_zero_paid_mode_offline_when_no_free_provider(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_ZERO_PAID_MODE", "1")
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "quota.json"))
    paid = _fake_provider("openai", result="paid-ok")
    router = pl.LLMRouter(priority=["openai"], providers=[paid])
    router.providers = {"openai": paid}
    try:
        router.chat([{"role": "user", "content": "hi"}])
    except pl.ProviderError as error:
        assert "All providers failed" in str(error) or "No providers are available" in str(error)
    else:
        raise AssertionError("expected ProviderError")


def test_zero_paid_mode_default_unchanged(monkeypatch, tmp_path):
    monkeypatch.delenv("ASH_ZERO_PAID_MODE", raising=False)
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "quota.json"))
    paid = _fake_provider("openai", result="paid-ok")
    router = pl.LLMRouter(priority=["openai"], providers=[paid])
    router.providers = {"openai": paid}
    assert router.available() == ["openai"]
    assert router.chat([{"role": "user", "content": "hi"}]) == "paid-ok"
