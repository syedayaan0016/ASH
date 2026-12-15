"""Policy gates for hybrid routing.

These tests encode the guarantees the audit found missing: an explicit
``provider=`` request must obey the same privacy, spend, cooldown, capability
and quota rules as automatic routing; quota persistence failures must be
visible; boolean flags must fail closed; and ``Retry-After`` must be clamped.
"""
from __future__ import annotations

import pytest

import automation.ai_planner as ai_planner
import automation.background_dev as background_dev
import providers.llm as pl
import providers.quota as pq
import providers.registry as reg
from providers import capabilities, images

MESSAGES = [{"role": "user", "content": "hi"}]


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self.ok = 200 <= status < 300
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}
        self.text = ""

    def json(self):
        return self._payload


def _fake(name, result=None, error=None):
    provider = _Always()
    provider.name = name
    provider.is_available.return_value = True
    provider.api_key.return_value = "configured"
    provider.env_key = "TEST_KEY"
    if error is not None:
        provider.chat.side_effect = error
    else:
        provider.chat.return_value = result
    return provider


class _Always:
    """Minimal provider stub with observable call counts."""

    def __init__(self):
        from unittest.mock import MagicMock
        self._mock = MagicMock()
        self.name = "stub"
        self.env_key = None
        self.is_available = self._mock.is_available
        self.api_key = self._mock.api_key
        self.chat = self._mock.chat
        self.is_available.return_value = True
        self.api_key.return_value = "configured"
        self.chat.return_value = "ok"


def _router(priority, providers):
    router = pl.LLMRouter(priority=priority, providers=providers)
    router.providers = {provider.name: provider for provider in providers}
    return router


# ---- G1/C1: explicit provider obeys the full policy -------------------

def test_explicit_cloud_provider_refused_in_local_only(monkeypatch):
    monkeypatch.setenv("ASH_LOCAL_ONLY", "on")
    cloud = _fake("gemini", "cloud")
    router = _router(["gemini"], [cloud])

    with pytest.raises(pl.ProviderError) as info:
        router.chat(MESSAGES, provider="gemini")

    assert "local-only mode" in str(info.value)
    assert cloud.chat.call_count == 0
    assert pl.classify_failure(info.value).kind == "configuration"


def test_explicit_local_provider_allowed_in_local_only(monkeypatch):
    monkeypatch.setenv("ASH_LOCAL_ONLY", "on")
    local = _fake("ollama", "local")
    router = _router(["ollama"], [local])

    assert router.chat(MESSAGES, provider="ollama") == "local"
    assert local.chat.call_count == 1


def test_explicit_paid_provider_refused_in_free_only(monkeypatch):
    monkeypatch.setenv("ASH_FREE_ONLY", "on")
    paid = _fake("openai", "paid")
    router = _router(["openai"], [paid])

    with pytest.raises(pl.ProviderError) as info:
        router.chat(MESSAGES, provider="openai")

    assert "free-only mode" in str(info.value)
    assert paid.chat.call_count == 0
    assert pl.classify_failure(info.value).kind == "configuration"


def test_explicit_provider_refused_while_cooling_down(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "q.json"))
    provider = _fake("gemini", "cloud")
    provider.is_available.return_value = True
    router = _router(["gemini"], [provider])
    router._cooldown("gemini", 120)

    with pytest.raises(pl.ProviderError, match="cooldown"):
        router.chat(MESSAGES, provider="gemini")
    assert provider.chat.call_count == 0


def test_explicit_provider_refused_when_quota_cooldown_active(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "q.json"))
    pq.get_quota_manager().set_cooldown("gemini", 120)
    provider = _fake("gemini", "cloud")
    router = _router(["gemini"], [provider])

    with pytest.raises(pl.ProviderError, match="cooldown"):
        router.chat(MESSAGES, provider="gemini")
    assert provider.chat.call_count == 0


def test_explicit_provider_refused_when_quota_exhausted(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "q.json"))
    monkeypatch.setattr(
        reg, "provider_limits", lambda: {"gemini": {"requests_per_day": 1}}
    )
    pq.get_quota_manager().record_request("gemini")
    provider = _fake("gemini", "cloud")
    router = _router(["gemini"], [provider])

    with pytest.raises(pl.ProviderError, match="exhausted daily quota"):
        router.chat(MESSAGES, provider="gemini")
    assert provider.chat.call_count == 0


def test_explicit_provider_refused_when_capability_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "q.json"))
    provider = _fake("gemini", "cloud")
    router = _router(["gemini"], [provider])

    with pytest.raises(pl.ProviderError, match="missing capabilities") as info:
        router.chat(MESSAGES, provider="gemini", required_capabilities=["vision"])
    assert provider.chat.call_count == 0
    assert pl.classify_failure(info.value).kind == "configuration"


def test_explicit_provider_broken_probe_is_a_refusal(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "q.json"))
    provider = _fake("gemini", "cloud")
    provider.is_available.side_effect = RuntimeError("probe exploded")
    router = _router(["gemini"], [provider])

    with pytest.raises(pl.ProviderError, match="not available"):
        router.chat(MESSAGES, provider="gemini")
    assert provider.chat.call_count == 0


def test_explicit_provider_outside_priority_still_works(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "q.json"))
    provider = _fake("gemini", "cloud")
    router = _router(["groq"], [provider])

    assert router.chat(MESSAGES, provider="gemini") == "cloud"
    assert provider.chat.call_count == 1


def test_explicit_success_records_quota_usage(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "q.json"))
    provider = _fake("gemini", "cloud")
    router = _router(["gemini"], [provider])
    before = pq.get_quota_manager().usage("gemini")["requests"]

    assert router.chat(MESSAGES, provider="gemini") == "cloud"
    after = pq.get_quota_manager().usage("gemini")["requests"]
    assert after == before + 1


def test_explicit_rate_limit_sets_cooldown(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "q.json"))
    provider = _fake(
        "gemini",
        error=pl.ProviderError("rate limited (HTTP 429).", status_code=429,
                               retry_after=0),
    )
    router = _router(["gemini"], [provider])

    with pytest.raises(pl.ProviderError, match="rate limited"):
        router.chat(MESSAGES, provider="gemini")
    assert router._in_cooldown("gemini") is True
    assert router._cooldown_remaining("gemini") > 0


def test_explicit_server_error_marks_degraded_and_cools(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "q.json"))
    provider = _fake(
        "gemini",
        error=pl.ProviderError("server error (HTTP 500).", status_code=500),
    )
    router = _router(["gemini"], [provider])

    with pytest.raises(pl.ProviderError, match="server error"):
        router.chat(MESSAGES, provider="gemini")
    assert router._health["gemini"] == "degraded"
    assert router._in_cooldown("gemini") is True


def test_explicit_auth_error_does_not_cool_down(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "q.json"))
    provider = _fake(
        "gemini",
        error=pl.ProviderError("HTTP 401: invalid api key", status_code=401),
    )
    router = _router(["gemini"], [provider])

    with pytest.raises(pl.ProviderError, match="401"):
        router.chat(MESSAGES, provider="gemini")
    assert router._in_cooldown("gemini") is False


# ---- C9: existing callers degrade to explicit errors -----------------

def test_run_development_records_failed_explicit_provider(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_LOCAL_ONLY", "on")
    monkeypatch.setenv("ASH_FREE_ONLY", "0")
    cloud = _fake("openai", "should-not-run")
    router = _router(["openai"], [cloud])
    monkeypatch.setattr(
        background_dev, "plan_task",
        lambda *args, **kwargs: [{"title": "Step", "description": "do it"}],
    )
    monkeypatch.setattr(
        background_dev, "llm_chat",
        lambda messages, provider=None, **kwargs: router.chat(
            messages, provider=provider
        ),
    )

    job = background_dev.run_development("Task", "Description", provider="openai")

    assert job["status"] == "failed"
    assert cloud.chat.call_count == 0
    assert "local-only" in (job.get("error") or "") or any(
        "local-only" in (step.get("error") or "") for step in job.get("steps", [])
    )


def test_ask_groq_refusal_is_explicit_and_does_not_egress(monkeypatch):
    monkeypatch.setenv("ASH_LOCAL_ONLY", "on")
    monkeypatch.setenv("ASH_FREE_ONLY", "0")
    cloud = _fake("groq", "should-not-run")
    router = _router(["groq"], [cloud])
    monkeypatch.setattr(
        ai_planner, "_llm_chat",
        lambda messages, provider=None, **kwargs: router.chat(
            messages, provider=provider
        ),
    )

    with pytest.raises(RuntimeError, match="local-only"):
        ai_planner.ask_groq("plan a change")
    assert cloud.chat.call_count == 0


# ---- G3/C4: boolean flags fail closed --------------------------------

@pytest.mark.parametrize("value", ["1", "true", "yes", "on", "TRUE", " on "])
def test_truthy_flags_are_recognized(monkeypatch, value):
    monkeypatch.setenv("ASH_LOCAL_ONLY", value)
    assert reg.env_flag("ASH_LOCAL_ONLY") is True
    assert pl._local_only_mode() is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off", "FALSE"])
def test_false_flags_are_recognized(monkeypatch, value):
    monkeypatch.setenv("ASH_FREE_ONLY", value)
    assert reg.env_flag("ASH_FREE_ONLY") is False
    assert _router([], [])._paid_allowed() is True


def test_unknown_flag_value_is_treated_as_unset(monkeypatch):
    monkeypatch.setenv("ASH_LOCAL_ONLY", "enabled")
    assert reg.env_flag("ASH_LOCAL_ONLY") is None
    assert pl._local_only_mode() is False


def test_local_only_spelling_on_blocks_default_cloud(monkeypatch):
    monkeypatch.setenv("ASH_LOCAL_ONLY", "on")
    cloud = _fake("gemini", "cloud")
    router = _router(["gemini"], [cloud])

    with pytest.raises(pl.ProviderError, match="local-only"):
        router.chat(MESSAGES)
    assert cloud.chat.call_count == 0


def test_free_only_spelling_on_blocks_paid_auto(monkeypatch):
    monkeypatch.setenv("ASH_FREE_ONLY", "on")
    paid = _fake("openai", "paid")
    router = _router(["openai"], [paid])

    with pytest.raises(pl.ProviderError, match="No providers are available"):
        router.chat(MESSAGES)
    assert paid.chat.call_count == 0


# ---- G4/C6: Retry-After clamp ----------------------------------------

def _retry_error(monkeypatch, tmp_path, header):
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "q.json"))
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append(1)
        return FakeResponse(status=429, headers={"Retry-After": header})

    monkeypatch.setattr(pl.requests, "request", fake_request)
    with pytest.raises(pl.ProviderError) as info:
        pl._request_with_retry("GET", "https://example.invalid", provider_id="gemini")
    return info.value, calls


def test_retry_after_zero_falls_back_to_default(monkeypatch, tmp_path):
    error, calls = _retry_error(monkeypatch, tmp_path, "0")
    assert error.retry_after > 0
    assert len(calls) == 1
    assert pq.get_quota_manager().cooldown_remaining("gemini") > 0


def test_retry_after_huge_value_is_capped(monkeypatch, tmp_path):
    error, _ = _retry_error(monkeypatch, tmp_path, "999999999")
    assert error.retry_after == reg.MAX_COOLDOWN_SECONDS


def test_retry_after_garbage_falls_back_to_default(monkeypatch, tmp_path):
    error, _ = _retry_error(monkeypatch, tmp_path, "not-a-date")
    assert error.retry_after == 300


def test_retry_after_past_date_falls_back_to_default(monkeypatch, tmp_path):
    error, _ = _retry_error(monkeypatch, tmp_path, "Wed, 01 Jan 2020 00:00:00 GMT")
    assert error.retry_after == 300


def test_classify_failure_clamps_retry_after():
    failure = pl.classify_failure(
        pl.ProviderError("rate limited (HTTP 429).", retry_after=0)
    )
    assert failure.kind == "rate_limit"
    assert failure.cooldown_seconds == 300


# ---- G2/C3: quota store failures are observable ----------------------

def test_quota_write_failure_raises_and_is_visible(tmp_path):
    path = tmp_path / "quota.json"
    path.mkdir()
    manager = pq.QuotaManager(path=path)

    with pytest.raises(pq.QuotaStoreError):
        manager.record_request("gemini")
    assert pq.quota_store_error(path) == "io"


def test_quota_corrupt_file_is_visible(tmp_path):
    path = tmp_path / "quota.json"
    path.write_text("{not json")
    manager = pq.QuotaManager(path=path)

    assert manager.store_error == "corrupt"
    assert pq.quota_store_error(path) == "corrupt"
    assert manager.usage("gemini")["requests"] == 0


def test_router_keeps_working_when_quota_store_fails(tmp_path, monkeypatch):
    path = tmp_path / "quota.json"
    path.mkdir()
    monkeypatch.setenv("ASH_QUOTA_FILE", str(path))
    provider = _fake("gemini", "ok")
    router = _router(["gemini"], [provider])

    assert router.chat(MESSAGES) == "ok"
    status = router.status()["gemini"]
    assert status["quota_store_error"] == "io"


def test_corrupt_store_is_visible_on_first_status_and_stays_auditable(
    tmp_path, monkeypatch
):
    path = tmp_path / "quota.json"
    path.write_text("{not json")
    monkeypatch.setenv("ASH_QUOTA_FILE", str(path))
    provider = _fake("gemini", "ok")
    router = _router(["gemini"], [provider])

    # The read happens inside status(); the flag must not lag one call behind.
    first = router.status()["gemini"]
    assert first["quota_store_error"] == "corrupt"
    assert first["quota_store_last_error"]["error"] == "corrupt"
    assert first["quota_store_last_error"]["at"] > 0

    # A successful write repairs the store and clears the current flag, but the
    # reset remains auditable instead of vanishing.
    assert router.chat(MESSAGES) == "ok"
    after = router.status()["gemini"]
    assert after["quota_store_error"] is None
    assert after["quota_store_last_error"]["error"] == "corrupt"


def test_quota_store_warning_is_throttled_per_provider(
    tmp_path, monkeypatch, caplog
):
    path = tmp_path / "quota.json"
    path.mkdir()
    monkeypatch.setenv("ASH_QUOTA_FILE", str(path))
    monkeypatch.setattr(pl, "_QUOTA_STORE_WARNED", set())
    provider = _fake("gemini", "ok")
    router = _router(["gemini"], [provider])

    with caplog.at_level("WARNING", logger="ash.providers.llm"):
        for _ in range(5):
            assert router.chat(MESSAGES) == "ok"

    hits = [r for r in caplog.records if "was not saved" in r.getMessage()]
    assert len(hits) == 1


def test_quota_store_warning_logs_again_after_recovery(
    tmp_path, monkeypatch, caplog
):
    path = tmp_path / "quota.json"
    path.mkdir()
    monkeypatch.setenv("ASH_QUOTA_FILE", str(path))
    monkeypatch.setattr(pl, "_QUOTA_STORE_WARNED", set())
    provider = _fake("gemini", "ok")
    router = _router(["gemini"], [provider])

    with caplog.at_level("WARNING", logger="ash.providers.llm"):
        assert router.chat(MESSAGES) == "ok"
        path.rmdir()
        path.write_text('{"providers": {}}')
        assert router.chat(MESSAGES) == "ok"
        path.unlink()
        path.mkdir()
        assert router.chat(MESSAGES) == "ok"

    hits = [r for r in caplog.records if "was not saved" in r.getMessage()]
    assert len(hits) == 2


def test_status_reports_quota_cooldown(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "q.json"))
    pq.get_quota_manager().set_cooldown("gemini", 120)
    provider = _fake("gemini", "ok")
    router = _router(["gemini"], [provider])

    status = router.status()["gemini"]
    assert status["in_cooldown"] is True
    assert status["cooldown_remaining"] > 0


# ---- C5: image generation respects the flags -------------------------

def test_local_only_blocks_image_generation(monkeypatch):
    monkeypatch.setenv("ASH_LOCAL_ONLY", "on")
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder")
    assert capabilities.image_providers()
    with pytest.raises(images.ImageError, match="local-only"):
        images.generate_image("a cat")


def test_free_only_blocks_paid_openai_images(monkeypatch):
    monkeypatch.setenv("ASH_FREE_ONLY", "on")
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder")
    with pytest.raises(images.ImageError, match="free-only"):
        images.generate_image("a cat", provider="openai")
