"""Tests for the unified provider registry (Phase 1)."""
from __future__ import annotations

from providers import registry


def test_registry_contains_required_providers():
    for pid in ("gemini", "groq", "cloudflare-workers-ai", "openrouter",
                 "sambanova", "ollama", "llama-cpp"):
        assert pid in registry.REGISTRY
        assert registry.get_provider(pid) is not None


def test_registry_metadata_shape():
    info = registry.get_provider("gemini")
    assert info.id == "gemini"
    assert info.endpoint.startswith("https://")
    assert "chat" in info.capabilities and info.capabilities["chat"] is True
    assert info.auth["type"] == "api_key"
    assert info.auth["env"] == "GEMINI_API_KEY"
    assert info.free_tier is True
    assert info.privacy == "public"
    assert info.retry_policy["max_attempts"] == 3


def test_unknown_quotas_are_never_assumed_unlimited():
    for pid in ("gemini", "llama-cpp"):
        info = registry.get_provider(pid)
        assert info.rate_limit is None
    assert registry.get_provider("groq").rate_limit is not None
    for pid in ("gemini", "groq", "openrouter", "llama-cpp"):
        assert registry.get_provider(pid).token_limit is None


def test_local_providers_are_marked_local():
    for pid in ("ollama", "llama-cpp"):
        info = registry.get_provider(pid)
        assert info.privacy == "local"
        assert info.capabilities["local"] is True


def test_registry_availability_follows_env(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert registry.get_provider("gemini").availability is False
    assert registry.get_provider("groq").availability is False
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    # availability is computed at import time; re-check the metadata builder
    import importlib
    importlib.reload(registry)
    assert registry.get_provider("groq").availability is True


def test_validate_local_endpoint_accepts_loopback():
    assert registry.validate_local_endpoint("http://localhost:11434") is True
    assert registry.validate_local_endpoint("http://127.0.0.1:8080") is True
    assert registry.validate_local_endpoint("http://[::1]:8080") is True


def test_validate_local_endpoint_rejects_remote_hosts():
    assert registry.validate_local_endpoint("http://evil.example.com:8080") is False
    assert registry.validate_local_endpoint("http://192.168.1.5:8080") is False
    assert registry.validate_local_endpoint("ftp://localhost:8080") is False
    assert registry.validate_local_endpoint("not a url") is False


def test_registry_status_has_no_secrets():
    status = registry.registry_status()
    text = str(status)
    for secret in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY",
                   "SAMBA_NOVA_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                   "PERPLEXITY_API_KEY", "DEEPSEEK_API_KEY", "CLOUDFLARE_WORKERS_AI_API_KEY"):
        assert secret not in text
