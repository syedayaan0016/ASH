"""Hybrid provider infrastructure tests.

Covers the adapters, retry/cooldown contract, quota accounting, routing
filters, privacy modes, cancellation and secret redaction. No real network
access is used.
"""
from __future__ import annotations

import datetime
import json
import threading
from unittest.mock import MagicMock

import pytest

import providers.llm as pl
import providers.quota as pq
import providers.registry as reg


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None, text=""):
        self.status_code = status
        self.ok = 200 <= status < 300
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}
        self.text = text

    def json(self):
        return self._payload


def _fake(name, result=None, error=None, capabilities=None):
    provider = MagicMock()
    provider.name = name
    provider.is_available.return_value = True
    provider.api_key.return_value = "configured"
    provider.env_key = "TEST_KEY"
    if capabilities is not None:
        provider.capabilities = capabilities
    if error is not None:
        provider.chat.side_effect = error
    else:
        provider.chat.return_value = result
    return provider


def _router(priority, providers):
    router = pl.LLMRouter(priority=priority, providers=providers)
    router.providers = {provider.name: provider for provider in providers}
    return router


# ---- registry / endpoint validation ---------------------------------

def test_cloudflare_account_id_validation():
    assert reg.validate_cloudflare_account_id("abc123_DEF-45") is True
    for value in ("", "../etc", "a/b", "x" * 65, "a b", "a?b"):
        assert reg.validate_cloudflare_account_id(value) is False


def test_local_endpoint_rejects_redirects_and_credentials():
    assert reg.validate_local_endpoint("http://127.0.0.1:11434") is True
    assert reg.validate_local_endpoint("http://user:pass@localhost:8080") is False
    assert reg.validate_local_endpoint("http://localhost:8080/?next=http://evil") is False
    assert reg.validate_local_endpoint("http://localhost:8080/#x") is False
    assert reg.validate_local_endpoint("http://localhost.evil.example") is False


def test_registry_status_excludes_secret_names_and_values(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSENTINEL123")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_SENTINEL123")
    text = str(reg.registry_status())
    assert "AIzaSENTINEL123" not in text
    assert "gsk_SENTINEL123" not in text
    assert "GEMINI_API_KEY" not in text


def test_cloudflare_requires_account_id(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_WORKERS_AI_API_KEY", "token")
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    provider = pl.CloudflareWorkersAIProvider()
    assert provider.is_available() is False
    with pytest.raises(pl.ProviderError, match="CLOUDFLARE_ACCOUNT_ID"):
        provider.chat([{"role": "user", "content": "hi"}])


def test_cloudflare_rejects_account_id_injection(monkeypatch):
    calls = []
    monkeypatch.setenv("CLOUDFLARE_WORKERS_AI_API_KEY", "token")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "../../evil")
    monkeypatch.setattr(pl.requests, "request",
                        lambda *a, **k: calls.append(1) or FakeResponse())
    provider = pl.CloudflareWorkersAIProvider()
    assert provider.is_available() is False
    with pytest.raises(pl.ProviderError, match="CLOUDFLARE_ACCOUNT_ID"):
        provider.chat([{"role": "user", "content": "hi"}])
    assert calls == []


def test_cloudflare_adapter_url_and_usage(monkeypatch):
    captured = {}

    def fake_request(method, url, **kwargs):
        captured.update(url=url, headers=kwargs.get("headers"),
                        json=kwargs.get("json"), kwargs=kwargs)
        return FakeResponse(payload={
            "choices": [{"message": {"content": "cloudflare-ok"}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4},
        })

    monkeypatch.setenv("CLOUDFLARE_WORKERS_AI_API_KEY", "token")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acc123")
    monkeypatch.setattr(pl.requests, "request", fake_request)
    provider = pl.CloudflareWorkersAIProvider()
    assert provider.chat([{"role": "user", "content": "hi"}]) == "cloudflare-ok"
    assert "/accounts/acc123/ai/v1/chat/completions" in captured["url"]
    assert captured["headers"]["Authorization"] == "Bearer token"
    assert captured["kwargs"]["allow_redirects"] is False
    assert pl._take_usage("cloudflare-workers-ai") == {
        "input_tokens": 3, "output_tokens": 4,
    }


def test_sambanova_adapter(monkeypatch):
    captured = {}

    def fake_request(method, url, **kwargs):
        captured.update(url=url, headers=kwargs.get("headers"), json=kwargs.get("json"))
        return FakeResponse(payload={
            "choices": [{"message": {"content": "samba-ok"}}],
        })

    monkeypatch.setenv("SAMBA_NOVA_API_KEY", "samba-token")
    monkeypatch.setattr(pl.requests, "request", fake_request)
    provider = pl.SambaNovaProvider()
    assert provider.chat([{"role": "user", "content": "hi"}]) == "samba-ok"
    assert captured["url"] == "https://api.sambanova.ai/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer samba-token"


def test_llama_cpp_rejects_remote_endpoint(monkeypatch):
    calls = []
    monkeypatch.setenv("LLAMACPP_ENDPOINT", "http://evil.example.com:8080")
    monkeypatch.setattr(pl.requests, "request",
                        lambda *a, **k: calls.append(1) or FakeResponse())
    provider = pl.LlamaCppProvider()
    assert provider.is_available() is False
    with pytest.raises(pl.ProviderError, match="loopback"):
        provider.chat([{"role": "user", "content": "hi"}])
    assert calls == []


def test_llama_cpp_local_chat_has_no_authorization(monkeypatch):
    captured = {}

    def fake_request(method, url, **kwargs):
        captured.update(url=url, headers=kwargs.get("headers"), kwargs=kwargs)
        return FakeResponse(payload={
            "choices": [{"message": {"content": "local-ok"}}],
        })

    monkeypatch.setenv("LLAMACPP_ENDPOINT", "http://127.0.0.1:8080")
    monkeypatch.setattr(pl.requests, "request", fake_request)
    provider = pl.LlamaCppProvider()
    assert provider.chat([{"role": "user", "content": "hi"}]) == "local-ok"
    assert captured["url"] == "http://127.0.0.1:8080/v1/chat/completions"
    assert "Authorization" not in captured["headers"]
    assert captured["kwargs"]["allow_redirects"] is False
    assert captured["kwargs"]["proxies"] == {"http": None, "https": None}


def test_llama_cpp_availability_probe(monkeypatch):
    monkeypatch.setenv("LLAMACPP_ENDPOINT", "http://127.0.0.1:8080")
    monkeypatch.setattr(pl.requests, "get",
                        lambda *a, **k: FakeResponse(status=200))
    provider = pl.LlamaCppProvider()
    assert provider.is_available() is True
    assert provider.is_available() is True


def test_ollama_rejects_remote_endpoint(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "http://192.168.1.10:11434")
    provider = pl.OllamaProvider()
    assert provider.is_available() is False
    with pytest.raises(pl.ProviderError, match="loopback"):
        provider.chat([{"role": "user", "content": "hi"}])


def test_missing_key_is_configuration_error(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    provider = pl.GroqProvider()
    assert provider.is_available() is False
    with pytest.raises(pl.ProviderError, match="GROQ_API_KEY"):
        provider.chat([{"role": "user", "content": "hi"}])


# ---- retry / 429 / 5xx / timeout ------------------------------------

def test_retry_after_parsing_seconds_and_http_date():
    assert pl.parse_retry_after("7") == 7
    assert pl.parse_retry_after("-1") is None
    assert pl.parse_retry_after("not-a-date") is None
    now = datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc)
    assert pl.parse_retry_after("Wed, 01 Jan 2020 00:00:30 GMT", now=now) == 30


def test_429_is_not_retried_and_sets_cooldown(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "quota.json"))
    monkeypatch.setattr(
        pl.requests, "request",
        lambda *a, **k: calls.append(1) or FakeResponse(
            status=429, headers={"Retry-After": "7"}
        ),
    )
    with pytest.raises(pl.ProviderError) as info:
        pl._request_with_retry("POST", "https://example.invalid",
                               provider_id="groq")
    assert info.value.status_code == 429
    assert info.value.retry_after == 7
    assert len(calls) == 1
    manager = pq.QuotaManager(path=tmp_path / "quota.json")
    assert manager.usage("groq")["rate_limit_responses"] == 1
    assert manager.cooldown_remaining("groq") > 0


def test_500_retries_then_raises(monkeypatch):
    calls = []
    sleeps = []
    monkeypatch.setattr(pl.time, "sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr(
        pl.requests, "request",
        lambda *a, **k: calls.append(1) or FakeResponse(status=500),
    )
    with pytest.raises(pl.ProviderError, match="server error"):
        pl._request_with_retry("POST", "https://example.invalid", max_attempts=3)
    assert len(calls) == 3
    assert sleeps == [1, 2]


def test_timeout_retries_and_redacts_url(monkeypatch):
    calls = []
    sleeps = []
    monkeypatch.setattr(pl.time, "sleep", lambda seconds: sleeps.append(seconds))

    def fail(*args, **kwargs):
        calls.append(1)
        raise pl.requests.Timeout("timed out for https://x?key=AIzaSECRET")

    monkeypatch.setattr(pl.requests, "request", fail)
    with pytest.raises(pl.ProviderError) as info:
        pl._request_with_retry("POST", "https://example.invalid", max_attempts=2)
    assert len(calls) == 2
    assert "AIzaSECRET" not in str(info.value)
    assert sleeps == [1]


def test_http_error_detail_is_redacted(monkeypatch):
    monkeypatch.setattr(
        pl.requests, "request",
        lambda *a, **k: FakeResponse(
            status=401,
            text="denied for https://x?token=SECRET_ABC and Authorization: Bearer xyz",
        ),
    )
    with pytest.raises(pl.ProviderError) as info:
        pl._request_with_retry("POST", "https://example.invalid")
    assert info.value.status_code == 401
    assert "SECRET_ABC" not in str(info.value)
    assert "xyz" not in str(info.value)


def test_router_honours_retry_after(monkeypatch, cooldown_tmp):
    limited = _fake("gemini", error=pl.ProviderError(
        "rate limited (HTTP 429).", status_code=429, retry_after=7
    ))
    backup = _fake("groq", result="backup")
    router = _router(["gemini", "groq"], [limited, backup])
    assert router.chat([{"role": "user", "content": "hi"}]) == "backup"
    remaining = router.cooldowns["gemini"] - router._now()
    assert 5 <= remaining <= 8


def test_401_and_403_do_not_cool_down(monkeypatch, cooldown_tmp):
    for status in (401, 403):
        failing = _fake("gemini", error=pl.ProviderError(
            f"HTTP {status}: denied", status_code=status
        ))
        backup = _fake("groq", result="ok")
        router = _router(["gemini", "groq"], [failing, backup])
        assert router.chat([{"role": "user", "content": "hi"}]) == "ok"
        assert not router._in_cooldown("gemini")
        assert router.chat([{"role": "user", "content": "hi"}]) == "ok"
        assert failing.chat.call_count == 2


def test_all_providers_failing_reports_offline():
    broken = _fake("gemini", error=pl.ProviderError("boom"))
    router = _router(["gemini"], [broken])
    with pytest.raises(pl.ProviderError) as info:
        router.chat([{"role": "user", "content": "hi"}])
    assert "All providers failed" in str(info.value)
    # The message must not assert a network state it cannot know; it names
    # the missing local fallback instead.
    assert "No local AI server" in str(info.value)
    assert "(offline)" not in str(info.value)


def test_no_provider_available_message():
    unavailable = _fake("gemini")
    unavailable.is_available.return_value = False
    router = _router(["gemini"], [unavailable])
    with pytest.raises(pl.ProviderError, match="No providers are available"):
        router.chat([{"role": "user", "content": "hi"}])


# ---- routing filters -------------------------------------------------

def test_local_fallback_runs_after_cloud_failure(monkeypatch):
    monkeypatch.setenv("ASH_FREE_ONLY", "0")
    cloud = _fake("gemini", error=pl.ProviderError("boom"))
    local = _fake("ollama", result="local")
    local.privacy = "local"
    router = _router(["gemini", "ollama"], [cloud, local])
    assert router.chat([{"role": "user", "content": "hi"}]) == "local"
    assert cloud.chat.call_count == 1
    assert local.chat.call_count == 1


def test_local_only_uses_real_provider_metadata(monkeypatch):
    """Real providers (not mocks) must be recognized as local by registry."""
    monkeypatch.setenv("ASH_LOCAL_ONLY", "1")
    monkeypatch.setattr(pl.OllamaProvider, "is_available", lambda self: True)
    monkeypatch.setattr(pl.LlamaCppProvider, "is_available", lambda self: True)
    router = pl.LLMRouter(
        priority=["gemini", "ollama", "llama-cpp", "openai"],
        providers=[pl.GeminiProvider(), pl.OllamaProvider(),
                   pl.LlamaCppProvider(), pl.OpenAIProvider()],
    )
    assert router.available() == ["ollama", "llama-cpp"]


def test_default_providers_include_both_local_adapters():
    names = {provider.name for provider in pl._default_providers()}
    assert "llama-cpp" in names
    assert "ollama" in names
    assert "cloudflare-workers-ai" in names
    assert "sambanova" in names


def test_local_only_mode_never_calls_cloud(monkeypatch, cooldown_tmp):
    monkeypatch.setenv("ASH_LOCAL_ONLY", "1")
    cloud = _fake("gemini", result="cloud")
    local = _fake("ollama", result="local")
    local.privacy = "local"
    router = _router(["gemini", "ollama"], [cloud, local])
    assert router.chat([{"role": "user", "content": "hi"}]) == "local"
    assert cloud.chat.called is False


def test_local_only_mode_without_local_is_explicit(monkeypatch, cooldown_tmp):
    monkeypatch.setenv("ASH_LOCAL_ONLY", "1")
    cloud = _fake("gemini", result="cloud")
    router = _router(["gemini"], [cloud])
    with pytest.raises(pl.ProviderError, match="local-only"):
        router.chat([{"role": "user", "content": "hi"}])


def test_prefer_local_reorders_eligible_providers(monkeypatch):
    monkeypatch.setenv("ASH_PREFER_LOCAL", "1")
    cloud = _fake("gemini", result="cloud")
    local = _fake("ollama", result="local")
    local.privacy = "local"
    router = _router(["gemini", "ollama"], [cloud, local])
    assert router.available() == ["ollama", "gemini"]
    assert router.chat([{"role": "user", "content": "hi"}]) == "local"


def test_free_only_skips_paid_provider(monkeypatch):
    monkeypatch.setenv("ASH_FREE_ONLY", "1")
    paid = _fake("openai", result="paid")
    free = _fake("gemini", result="free")
    router = _router(["gemini", "openai"], [free, paid])
    assert router.available() == ["gemini"]
    assert router.chat([{"role": "user", "content": "hi"}]) == "free"
    assert paid.chat.called is False


def test_free_only_filters_unknown_provider(monkeypatch):
    monkeypatch.setenv("ASH_FREE_ONLY", "1")
    unknown = _fake("custom", result="x")
    router = _router(["custom"], [unknown])
    assert router.available() == []


def test_quota_exhaustion_skips_provider(monkeypatch, tmp_path):
    path = tmp_path / "quota.json"
    entry = pq.new_entry(day=pq._today())
    entry["daily_requests"] = 1000
    path.write_text(json.dumps({"day": pq._today(), "providers": {"groq": entry}}))
    monkeypatch.setenv("ASH_QUOTA_FILE", str(path))
    provider = _fake("groq", result="never")
    router = _router(["groq"], [provider])
    assert router.available() == []
    with pytest.raises(pl.ProviderError, match="No providers are available"):
        router.chat([{"role": "user", "content": "hi"}])


def test_capability_filter_skips_unsupported_provider():
    unsupported = _fake("custom", result="x",
                        capabilities={"chat": True, "system_prompt": False})
    supported = _fake("gemini", result="y")
    router = _router(["custom", "gemini"], [unsupported, supported])
    assert router.available(required_capabilities=["system_prompt"]) == ["gemini"]


def test_cancellation_stops_failover():
    event = threading.Event()

    def fail(*args, **kwargs):
        event.set()
        raise pl.ProviderError("boom")

    first = _fake("gemini", result="x")
    first.chat.side_effect = fail
    second = _fake("groq", result="y")
    router = _router(["gemini", "groq"], [first, second])
    with pytest.raises(pl.ProviderError, match="cancelled"):
        router.chat([{"role": "user", "content": "hi"}], cancel_event=event)
    assert second.chat.called is False


def test_provider_status_contains_no_secrets(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSTATUS_SECRET")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_STATUS_SECRET")
    router = pl.LLMRouter(
        priority=["gemini", "groq"],
        providers=[pl.GeminiProvider(), pl.GroqProvider()],
    )
    text = json.dumps(router.status(), default=str)
    assert "AIzaSTATUS_SECRET" not in text
    assert "gsk_STATUS_SECRET" not in text


def test_secret_redaction_patterns():
    cases = (
        "GET https://api.example/v1?key=AIzaSECRET&x=1",
        "Authorization: Bearer supersecret",
        "x-api-key: cf_super_secret",
        "token=abc123",
    )
    for text in cases:
        cleaned = pl.sanitize_error(Exception(text))
        assert "AIzaSECRET" not in cleaned
        assert "supersecret" not in cleaned
        assert "cf_super_secret" not in cleaned
        assert "abc123" not in cleaned


# ---- quota -----------------------------------------------------------

def test_quota_daily_reset_keeps_lifetime_totals(tmp_path):
    path = tmp_path / "quota.json"
    entry = pq.new_entry(day="2000-01-01")
    entry.update({"requests": 9, "daily_requests": 9,
                  "daily_input_tokens": 50, "daily_output_tokens": 50})
    path.write_text(json.dumps({"day": "2000-01-01",
                                "providers": {"gemini": entry}}))
    manager = pq.QuotaManager(path=path)
    usage = manager.usage("gemini")
    assert usage["requests"] == 9
    assert usage["daily_requests"] == 0
    assert usage["daily_input_tokens"] == 0
    assert usage["day"] == pq._today()


def test_quota_token_budget_is_enforced(tmp_path):
    manager = pq.QuotaManager(path=tmp_path / "quota.json")
    limits = {"local": {"requests_per_day": None, "tokens_per_day": 10}}
    manager.record_request("local", input_tokens=6, output_tokens=4)
    assert manager.remaining("local", limits) == 0
    assert manager.is_exhausted("local", limits) is True


def test_quota_concurrent_updates_are_not_lost(tmp_path):
    path = tmp_path / "quota.json"

    def worker():
        manager = pq.QuotaManager(path=path)
        for _ in range(5):
            manager.record_request("gemini", input_tokens=1)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    usage = pq.QuotaManager(path=path).usage("gemini")
    assert usage["requests"] == 40
    assert usage["input_tokens"] == 40


def test_quota_corrupt_file_is_reset_not_crashed(tmp_path):
    path = tmp_path / "quota.json"
    path.write_text("{not json")
    manager = pq.QuotaManager(path=path)
    assert manager.usage("gemini")["requests"] == 0


def test_quota_file_is_owner_only(tmp_path):
    path = tmp_path / "quota.json"
    manager = pq.QuotaManager(path=path)
    manager.record_request("gemini")
    assert (path.stat().st_mode & 0o777) == 0o600


def test_quota_unknown_limit_stays_unknown(tmp_path):
    manager = pq.QuotaManager(path=tmp_path / "quota.json")
    manager.record_request("gemini")
    assert manager.remaining("gemini") is None
    assert manager.is_exhausted("gemini") is False
