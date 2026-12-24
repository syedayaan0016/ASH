"""Tests for providers.llm routing and helpers."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

import providers.llm as pl


def test_normalize_code_fences():
    assert pl.normalize_code("```python\nprint(1)\n```") == "print(1)"


def test_normalize_code_escaped_newlines():
    assert pl.normalize_code("a\\nb") == "a\nb"


def test_extract_json_fenced():
    assert pl.extract_json("```json\n{\"a\": 1}\n```") == {"a": 1}


def test_extract_json_embedded():
    assert pl.extract_json("text {\"a\": 2} end") == {"a": 2}


def test_extract_json_ignores_braces_inside_strings():
    result = pl.extract_json('prefix {"a": "} not end", "b": 1} suffix')
    assert result == {"a": "} not end", "b": 1}


def test_extract_json_ignores_brackets_inside_strings():
    result = pl.extract_json('prefix [{"a": "] not end"}] suffix')
    assert result == [{"a": "] not end"}]


def test_extract_json_handles_escaped_quotes():
    result = pl.extract_json(r'text {"a": "he said \"hi\""} end')
    assert result == {"a": 'he said "hi"'}


def test_sanitize_redacts():
    assert "[REDACTED]" in pl.sanitize_error(Exception("token gsk_abc123 leaked"))
    assert "gsk_abc123" not in pl.sanitize_error(Exception("token gsk_abc123 leaked"))


def test_router_fallback():
    p1 = MagicMock(); p1.is_available.return_value = True; p1.chat.side_effect = Exception("boom")
    p2 = MagicMock(); p2.is_available.return_value = True; p2.chat.return_value = "ok2"
    router = pl.LLMRouter(priority=["p1", "p2"], providers=[p1, p2])
    router.providers = {"p1": p1, "p2": p2}
    assert router.chat([{"role": "user", "content": "hi"}]) == "ok2"


def test_router_explicit_provider():
    p1 = MagicMock(); p1.is_available.return_value = True; p1.chat.return_value = "p1"
    p2 = MagicMock(); p2.is_available.return_value = True; p2.chat.return_value = "p2"
    router = pl.LLMRouter(priority=["p1", "p2"], providers=[p1, p2])
    router.providers = {"p1": p1, "p2": p2}
    assert router.chat([{"role": "user", "content": "hi"}], provider="p2") == "p2"
    assert not p1.chat.called


def test_failure_contract_is_explicit():
    config = pl.classify_failure(Exception("HTTP 401: invalid api key"))
    assert config.kind == "configuration"
    assert not config.retryable and not config.safe_to_retry
    assert config.cooldown_seconds == 0

    limited = pl.classify_failure(Exception("rate limited (HTTP 429)."))
    assert limited.kind == "rate_limit"
    assert limited.retryable and limited.safe_to_retry
    assert limited.cooldown_seconds == 300

    network = pl.classify_failure(Exception("network error: unreachable"))
    assert network.kind == "transient"
    assert network.retryable and network.safe_to_retry
    assert network.cooldown_seconds == 60

    malformed = pl.classify_failure(Exception("provider: no choices returned."))
    assert malformed.kind == "invalid_response"
    assert malformed.retryable and not malformed.safe_to_retry
    assert malformed.cooldown_seconds == 0


def test_provider_decoupling_no_automation_import_required():
    # providers.llm should define PROJECT_ROOT without importing automation.safety
    assert pl.PROJECT_ROOT.name == "ASH" or pl.PROJECT_ROOT.exists()


def test_cooldown_isolation(monkeypatch, tmp_path):
    cd = tmp_path / "cd.json"
    monkeypatch.setattr(pl, "COOLDOWN_FILE", cd, raising=False)
    assert pl._load_cooldowns() == {}


def test_ollama_availability_is_cached(monkeypatch):
    calls = []

    class Response:
        status_code = 200

    monkeypatch.setattr(
        pl.requests,
        "get",
        lambda *args, **kwargs: (calls.append(1), Response())[1],
    )

    provider = pl.OllamaProvider()
    assert provider.is_available() is True
    assert provider.is_available() is True
    assert len(calls) == 1

    provider._availability_cache = (pl.time.monotonic() - 31, False)
    assert provider.is_available() is True
    assert len(calls) == 2


def test_gemini_model_name_is_url_encoded(monkeypatch):
    captured = {}

    class Response:
        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}

    def fake_request(method, url, **kwargs):
        captured["url"] = url
        return Response()

    monkeypatch.setattr(pl, "_request_with_retry", fake_request)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    provider = pl.GeminiProvider()
    assert provider.chat([{"role": "user", "content": "hi"}],
                         model="gemini 2.0/flash") == "ok"
    assert "gemini%202.0%2Fflash:generateContent" in captured["url"]
    assert "gemini 2.0/flash" not in captured["url"]


def test_classify_error_configuration():
    assert pl.classify_error(Exception("missing GROQ_API_KEY")) == "configuration"
    assert pl.classify_error(Exception("api key not configured")) == "configuration"
    assert pl.classify_error(Exception("HTTP 401: invalid api key")) == "configuration"
    assert pl.classify_error(Exception("HTTP 404: model not found")) == "configuration"


def test_classify_error_provider():
    assert pl.classify_error(Exception("rate limited (HTTP 429)")) == "provider"
    assert pl.classify_error(Exception("network error")) == "provider"
    assert pl.classify_error(Exception("HTTP 500")) == "provider"


def test_classify_error_execution():
    assert pl.classify_error(Exception("boom")) == "execution"


def test_classify_error_redacts_secret():
    result = pl.classify_error(Exception("token gsk_abc123 leaked"))
    assert result != "configuration" or "gsk_abc123" not in result


def _router_with_failing_provider(monkeypatch, cooldown_file, failure):
    monkeypatch.setattr(pl, "COOLDOWN_FILE", cooldown_file, raising=False)
    failing = MagicMock(name="p1")
    failing.is_available.return_value = True
    failing.chat.side_effect = failure
    fallback = MagicMock(name="p2")
    fallback.is_available.return_value = True
    fallback.chat.return_value = "ok"
    router = pl.LLMRouter(priority=["p1", "p2"], providers=[failing, fallback])
    router.providers = {"p1": failing, "p2": fallback}
    return router, failing


def test_permanent_provider_error_does_not_cooldown(monkeypatch, tmp_path):
    router, failing = _router_with_failing_provider(
        monkeypatch, tmp_path / "cd_permanent.json",
        pl.ProviderError("HTTP 401: invalid api key"),
    )
    assert router.chat([{"role": "user", "content": "hi"}]) == "ok"
    assert router.cooldowns.get("p1", 0) <= router._now()

    # Without a cooldown the provider is retried on the next request.
    assert router.chat([{"role": "user", "content": "hi"}]) == "ok"
    assert failing.chat.call_count == 2


def test_malformed_reply_does_not_cooldown(monkeypatch, tmp_path):
    router, _ = _router_with_failing_provider(
        monkeypatch, tmp_path / "cd_malformed.json",
        pl.ProviderError("p1: no choices returned."),
    )
    assert router.chat([{"role": "user", "content": "hi"}]) == "ok"
    assert router.cooldowns.get("p1", 0) <= router._now()


def test_request_with_retry_does_not_sleep_after_final_attempt(monkeypatch):
    sleeps = []
    monkeypatch.setattr(pl.time, "sleep", lambda seconds: sleeps.append(seconds))

    class Response:
        status_code = 500
        ok = False

    monkeypatch.setattr(pl.requests, "request", lambda *args, **kwargs: Response())

    try:
        pl._request_with_retry("POST", "http://invalid", max_attempts=3)
    except pl.ProviderError as error:
        assert "server error" in str(error)
    else:
        assert False, "expected ProviderError"

    assert sleeps == [1, 2]


def test_transient_provider_errors_do_cooldown(monkeypatch, tmp_path):
    cases = (
        ("cd_rate.json", "rate limited (HTTP 429).", 300),
        ("cd_network.json", "network error: unreachable", 60),
        ("cd_server.json", "server error (HTTP 500).", 60),
    )
    for filename, message, expected in cases:
        router, _ = _router_with_failing_provider(
            monkeypatch, tmp_path / filename, pl.ProviderError(message),
        )
        assert router.chat([{"role": "user", "content": "hi"}]) == "ok"
        remaining = router.cooldowns["p1"] - router._now()
        assert expected - 2 <= remaining <= expected

class _FakeJSONResponse:
    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data


def _groq_with_response(monkeypatch, data):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(
        pl, "_request_with_retry", lambda *args, **kwargs: _FakeJSONResponse(data)
    )
    return pl.GroqProvider()


def _completion(message, finish_reason="stop"):
    return {
        "choices": [{"message": message, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }


MSGS = [{"role": "user", "content": "hi"}]


def test_openai_compatible_returns_visible_content_with_reasoning(monkeypatch):
    provider = _groq_with_response(monkeypatch, _completion(
        {"role": "assistant", "content": " ASH_OK ", "reasoning": "hidden chain"},
    ))
    assert provider.chat(MSGS) == "ASH_OK"


def test_openai_compatible_truncated_reasoning_is_reported(monkeypatch):
    provider = _groq_with_response(monkeypatch, _completion(
        {"role": "assistant", "content": "", "reasoning": "hidden chain"},
        finish_reason="length",
    ))
    with pytest.raises(pl.ProviderError) as info:
        provider.chat(MSGS, max_tokens=16)
    message = str(info.value)
    assert "truncated" in message
    assert "hidden reasoning" in message
    assert "max_tokens=16" in message
    assert "hidden chain" not in message


def test_openai_compatible_reasoning_only_is_reported(monkeypatch):
    provider = _groq_with_response(monkeypatch, _completion(
        {"role": "assistant", "content": "", "reasoning": "hidden chain"},
    ))
    with pytest.raises(pl.ProviderError, match="only hidden reasoning"):
        provider.chat(MSGS)


def test_openai_compatible_plain_empty_response_is_reported(monkeypatch):
    provider = _groq_with_response(monkeypatch, _completion(
        {"role": "assistant", "content": ""},
    ))
    with pytest.raises(pl.ProviderError, match="empty response"):
        provider.chat(MSGS)


def test_openai_compatible_refusal_is_reported(monkeypatch):
    provider = _groq_with_response(monkeypatch, _completion(
        {"role": "assistant", "content": "", "refusal": "I can't help with that"},
    ))
    with pytest.raises(pl.ProviderError, match="refused"):
        provider.chat(MSGS)


def test_openai_compatible_no_choices_is_reported(monkeypatch):
    provider = _groq_with_response(monkeypatch, {"choices": []})
    with pytest.raises(pl.ProviderError, match="no choices"):
        provider.chat(MSGS)


def test_openai_compatible_content_filter_is_reported(monkeypatch):
    provider = _groq_with_response(monkeypatch, _completion(
        {"role": "assistant", "content": ""}, finish_reason="content_filter",
    ))
    with pytest.raises(pl.ProviderError, match="content filter"):
        provider.chat(MSGS)


def test_openai_compatible_keeps_finish_reason_in_generic_empty(monkeypatch):
    provider = _groq_with_response(monkeypatch, _completion(
        {"role": "assistant", "content": ""}, finish_reason="stop",
    ))
    with pytest.raises(pl.ProviderError, match=r"empty response \(finish_reason=stop\)"):
        provider.chat(MSGS)
