"""OpenAI-compatible provider ``stream()``: SSE parsing, pre-delta failures.

Hermetic: ``providers.llm.requests.request`` is replaced with a fake
streaming response; no network access.
"""

import json

import pytest

import providers.llm as pl


def _sse_line(text):
    return "data: " + json.dumps(
        {"choices": [{"delta": {"content": text}}]})


class FakeStreamResponse:
    def __init__(self, lines, status=200, headers=None, fail_after=None):
        self.status_code = status
        self.ok = 200 <= status < 300
        self.headers = headers or {}
        self._lines = lines
        self._fail_after = fail_after
        self.text = "upstream error detail"
        self.closed = False

    def iter_lines(self, decode_unicode=True):
        for index, line in enumerate(self._lines):
            if self._fail_after is not None and index == self._fail_after:
                raise RuntimeError("connection dropped mid-stream")
            yield line

    def json(self):
        return {"error": "upstream error detail"}

    def close(self):
        self.closed = True


def _install(monkeypatch, response, capture=None):
    def fake_request(method, url, **kwargs):
        if capture is not None:
            capture["method"] = method
            capture["url"] = url
            capture["kwargs"] = kwargs
        return response

    monkeypatch.setattr(pl.requests, "request", fake_request)


MSGS = [{"role": "user", "content": "hi"}]


def test_stream_yields_deltas_and_done(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    lines = [
        "data: " + json.dumps({"choices": [{"delta": {"role": "assistant"}}]}),
        _sse_line("Hello "),
        "",
        ": keepalive",
        _sse_line("world"),
        "data: [DONE]",
    ]
    response = FakeStreamResponse(lines)
    capture = {}
    _install(monkeypatch, response, capture)
    provider = pl.GroqProvider()
    assert list(provider.stream(MSGS)) == ["Hello ", "world"]
    assert capture["url"].endswith("/chat/completions")
    assert capture["kwargs"]["json"]["stream"] is True
    assert capture["kwargs"]["stream"] is True
    assert capture["kwargs"]["headers"]["Authorization"] == "Bearer test-key"
    assert response.closed is True


def test_stream_missing_key_fails_before_any_request(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    calls = []
    monkeypatch.setattr(pl.requests, "request",
                        lambda *a, **k: calls.append(1))
    provider = pl.GroqProvider()
    with pytest.raises(pl.ProviderError, match="GROQ_API_KEY"):
        list(provider.stream(MSGS))
    assert calls == []


def test_stream_http_error_fails_before_first_delta(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    _install(monkeypatch, FakeStreamResponse([], status=500))
    provider = pl.GroqProvider()
    with pytest.raises(pl.ProviderError) as info:
        list(provider.stream(MSGS))
    assert info.value.status_code == 500


def test_stream_empty_response_raises(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    _install(monkeypatch, FakeStreamResponse(["data: [DONE]"]))
    provider = pl.GroqProvider()
    with pytest.raises(pl.ProviderError, match="empty response"):
        list(provider.stream(MSGS))


def test_stream_midstream_failure_propagates_after_delta(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    response = FakeStreamResponse(
        [_sse_line("Hello "), _sse_line("world")], fail_after=1)
    _install(monkeypatch, response)
    provider = pl.GroqProvider()
    gen = provider.stream(MSGS)
    assert next(gen) == "Hello "
    with pytest.raises(RuntimeError, match="mid-stream"):
        next(gen)
    assert response.closed is True


def test_stream_429_records_rate_limit(monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("ASH_QUOTA_FILE", str(tmp_path / "quota.json"))
    _install(monkeypatch, FakeStreamResponse(
        [], status=429, headers={"Retry-After": "7"}))
    provider = pl.GroqProvider()
    with pytest.raises(pl.ProviderError) as info:
        list(provider.stream(MSGS))
    assert info.value.status_code == 429
    assert info.value.retry_after == 7


class _NoStreamProvider:
    name = "nostream"

    def is_available(self):
        return True

    def chat(self, messages, model=None, temperature=0.2, max_tokens=2048,
             timeout=60):
        return "whole reply"


def test_router_falls_back_when_stream_fails_before_delta(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    # Unknown fake provider is not free-tier registered; allow paid routing
    # so eligibility matches test_streaming_router.py's fakes.
    monkeypatch.setenv("ASH_FREE_ONLY", "0")
    _install(monkeypatch, FakeStreamResponse([], status=500))
    groq = pl.GroqProvider()
    router = pl.LLMRouter()
    router.providers = {"groq": groq, "nostream": _NoStreamProvider()}
    router.priority = ["groq", "nostream"]
    assert list(router.chat_stream(MSGS)) == ["whole reply"]


def test_cloudflare_stream_uses_account_url(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_WORKERS_AI_API_KEY", "token")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "account123")
    capture = {}
    _install(monkeypatch,
             FakeStreamResponse([_sse_line("hi"), "data: [DONE]"]), capture)
    provider = pl.CloudflareWorkersAIProvider()
    assert list(provider.stream(MSGS)) == ["hi"]
    assert capture["url"] == (
        "https://api.cloudflare.com/client/v4/accounts/"
        "account123/ai/v1/chat/completions")


def test_stream_reasoning_only_reports_truncation(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    lines = [
        "data: " + json.dumps({"choices": [
            {"delta": {"reasoning": "hidden chain"}, "finish_reason": None}]}),
        "data: " + json.dumps({"choices": [
            {"delta": {}, "finish_reason": "length"}]}),
        "data: [DONE]",
    ]
    _install(monkeypatch, FakeStreamResponse(lines))
    provider = pl.GroqProvider()
    with pytest.raises(pl.ProviderError, match="hidden reasoning"):
        list(provider.stream(MSGS))


def test_stream_reasoning_does_not_hide_visible_content(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    lines = [
        "data: " + json.dumps({"choices": [
            {"delta": {"reasoning": "hidden chain"}}]}),
        _sse_line("ASH_OK"),
        "data: [DONE]",
    ]
    _install(monkeypatch, FakeStreamResponse(lines))
    assert list(pl.GroqProvider().stream(MSGS)) == ["ASH_OK"]


def test_stream_content_filter_is_reported(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    lines = [
        "data: " + json.dumps({"choices": [
            {"delta": {}, "finish_reason": "content_filter"}]}),
        "data: [DONE]",
    ]
    _install(monkeypatch, FakeStreamResponse(lines))
    with pytest.raises(pl.ProviderError, match="content filter"):
        list(pl.GroqProvider().stream(MSGS))


def test_registry_streaming_capability_matches_adapters():
    """The declared capability must match what the adapter can really do."""
    from providers.registry import provider_ids, get_provider

    router = pl.LLMRouter()
    mismatches = []
    for pid in provider_ids():
        adapter = router.providers.get(pid)
        if adapter is None:
            continue
        declared = bool(get_provider(pid).capabilities.get("streaming"))
        actual = callable(getattr(adapter, "stream", None))
        if declared != actual:
            mismatches.append((pid, declared, actual))
    assert mismatches == []
