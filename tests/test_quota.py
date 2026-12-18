"""Tests for the persistent provider quota manager (Phase 5)."""
from __future__ import annotations

import pytest

from providers import quota


def test_record_request_tracks_usage(tmp_path):
    manager = quota.QuotaManager(path=tmp_path / "quota.json")
    manager.record_request("gemini", input_tokens=10, output_tokens=5)
    manager.record_request("gemini", input_tokens=7)
    manager.record_rate_limit("groq")
    usage = manager.usage("gemini")
    assert usage["requests"] == 2
    assert usage["input_tokens"] == 17
    assert usage["output_tokens"] == 5
    assert usage["rate_limit_responses"] == 0
    groq = manager.usage("groq")
    assert groq["requests"] == 1
    assert groq["rate_limit_responses"] == 1


def test_unknown_limit_is_not_unlimited(tmp_path):
    manager = quota.QuotaManager(path=tmp_path / "quota.json")
    limits = {"gemini": {"requests_per_day": 5}}
    assert manager.remaining("gemini", limits) == 5
    for _ in range(5):
        manager.record_request("gemini")
    assert manager.is_exhausted("gemini", limits) is True
    assert manager.remaining("unknown", None) is None
    assert manager.is_exhausted("unknown", None) is False


def test_cooldown_recording(tmp_path):
    manager = quota.QuotaManager(path=tmp_path / "quota.json")
    manager.set_cooldown("groq", 120)
    assert manager.cooldown_remaining("groq") > 0
    manager.record_rate_limit("groq")
    assert manager.usage("groq")["rate_limit_responses"] == 1


def test_quota_persists(tmp_path):
    path = tmp_path / "quota.json"
    manager = quota.QuotaManager(path=path)
    manager.record_request("gemini", input_tokens=3)
    manager2 = quota.QuotaManager(path=path)
    assert manager2.usage("gemini")["input_tokens"] == 3


def test_invalid_status_rejected(tmp_path):
    manager = quota.QuotaManager(path=tmp_path / "quota.json")
    with pytest.raises(ValueError):
        manager.record_request("gemini", status="bogus")


def test_spend_limit_override_enforced(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_GROQ_DAILY_REQUEST_LIMIT", "3")
    manager = quota.QuotaManager(path=tmp_path / "quota.json")
    limits = {"groq": {"requests_per_day": 100}}
    assert manager.remaining("groq", limits) == 3
    for _ in range(3):
        manager.record_request("groq")
    assert manager.is_exhausted("groq", limits) is True


def test_spend_limit_token_override_enforced(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_GROQ_DAILY_TOKEN_LIMIT", "20")
    manager = quota.QuotaManager(path=tmp_path / "quota.json")
    limits = {"groq": {"tokens_per_day": 1000}}
    assert manager.remaining_tokens("groq", limits) == 20
    manager.record_request("groq", input_tokens=5, output_tokens=5)
    assert manager.remaining_tokens("groq", limits) == 10


def test_invalid_spend_limit_ignored(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("ASH_GROQ_DAILY_REQUEST_LIMIT", "not-a-number")
    monkeypatch.setenv("ASH_GROQ_DAILY_TOKEN_LIMIT", "-5")
    manager = quota.QuotaManager(path=tmp_path / "quota.json")
    limits = {"groq": {"requests_per_day": 100}}
    assert manager.remaining("groq", limits) == 100
    assert manager.remaining_tokens("groq", limits) is None
    assert "Ignoring invalid spend limit" in caplog.text
    assert "Ignoring non-positive spend limit" in caplog.text


def test_spend_limit_only_for_its_provider(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_GROQ_DAILY_REQUEST_LIMIT", "2")
    manager = quota.QuotaManager(path=tmp_path / "quota.json")
    limits = {"groq": {"requests_per_day": 100}, "gemini": {"requests_per_day": 100}}
    assert manager.remaining("groq", limits) == 2
    assert manager.remaining("gemini", limits) == 100


def test_cached_input_tokens_tracked(tmp_path):
    manager = quota.QuotaManager(path=tmp_path / "quota.json")
    manager.record_request("gemini", input_tokens=100, output_tokens=20,
                           cached_input_tokens=60)
    entry = manager.usage("gemini")
    assert entry["cached_input_tokens"] == 60
    assert entry["daily_cached_input_tokens"] == 60
    manager.record_request("gemini", cached_input_tokens=5)
    assert manager.usage("gemini")["cached_input_tokens"] == 65


def test_snapshot_cache_sees_external_writes(tmp_path):
    path = tmp_path / "quota.json"
    manager = quota.QuotaManager(path=path)
    manager.record_request("groq")
    assert manager.usage("groq")["requests"] == 1
    # Another process writes to the same store: the next read must not be stale.
    other = quota.QuotaManager(path=path)
    other.record_request("groq")
    other.record_request("groq")
    assert manager.usage("groq")["requests"] == 3


def test_entry_helpers_for_router(tmp_path):
    manager = quota.QuotaManager(path=tmp_path / "quota.json")
    assert manager.cooldown_remaining_from_entry({"cooldown_until": 0}) == 0
    assert manager.cooldown_remaining_from_entry(None) == 0
    future = __import__("time").time() + 60
    assert manager.cooldown_remaining_from_entry({"cooldown_until": future}) > 0
    limits = {"groq": {"requests_per_day": 1}}
    assert manager.is_exhausted_from_entry(
        "groq", {"daily_requests": 1}, limits) is True
    assert manager.is_exhausted_from_entry(
        "groq", {"daily_requests": 0}, limits) is False
