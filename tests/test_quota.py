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
