"""Hermetic tests for ``core.assistant.chat_stream`` (Part 2).

The provider stream is always faked; no network or real provider is used.
Memory/profile state is redirected into ``tmp_path`` (see also the shared
``isolated_runtime_state`` fixture in ``tests/conftest.py``).
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import core.assistant as ca
import core.memory as cm
import providers.llm as pl


class _FakeProvider:
    def is_available(self):
        return True


class _FakeRouter:
    providers = {"fake": _FakeProvider()}

    def status(self):
        return {}


@pytest.fixture
def stream_env(tmp_path, monkeypatch):
    """Redirect memory into tmp_path and stub the provider router."""
    mem_dir = tmp_path / "memory"
    mem_dir.mkdir()
    mem_file = mem_dir / "chat.json"
    mem_file.write_text("[]")
    monkeypatch.setattr(ca, "MEMORY", str(mem_file))
    monkeypatch.setattr(cm, "PROFILE_FILE", mem_dir / "profile.json")
    monkeypatch.setattr(ca, "get_router", lambda: _FakeRouter())
    ca.LAST_CONTEXT.clear()
    yield mem_file
    ca.LAST_CONTEXT.clear()


def _saved_messages(mem_file):
    return json.loads(mem_file.read_text())


def test_chat_stream_yields_deltas_in_order_and_saves_memory(
    stream_env, monkeypatch
):
    calls = []

    def fake_stream(messages, temperature=None, max_tokens=None,
                    cancel_event=None):
        calls.append({
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "cancel_event": cancel_event,
        })
        yield "Hello "
        yield "world"

    monkeypatch.setattr(ca, "llm_stream", fake_stream)

    deltas = list(ca.chat_stream("hi there"))

    assert deltas == ["Hello ", "world"]
    assert "".join(deltas) == "Hello world"
    # The stream received chat()'s prompt parameters and the built prompt.
    assert len(calls) == 1
    assert calls[0]["temperature"] == 0.8
    assert calls[0]["max_tokens"] == 500
    assert calls[0]["cancel_event"] is None
    assert calls[0]["messages"][-1] == {"role": "user", "content": "hi there"}
    # Memory saved exactly once, with the joined reply.
    assert _saved_messages(stream_env) == [
        {"role": "user", "content": "hi there"},
        {"role": "assistant", "content": "Hello world"},
    ]
    assert ca.LAST_CONTEXT["ai_used"] is True
    assert ca.LAST_CONTEXT["input_chars"] == len("hi there")


def test_chat_stream_interrupted_stores_partial_and_reraises(
    stream_env, monkeypatch
):
    def fake_stream(messages, temperature=None, max_tokens=None,
                    cancel_event=None):
        yield "Hello "
        raise pl.StreamInterrupted(
            partial="Hello ", provider="x",
            error=pl.ProviderError("connection dropped"),
        )

    monkeypatch.setattr(ca, "llm_stream", fake_stream)

    deltas = []
    with pytest.raises(pl.StreamInterrupted) as excinfo:
        for delta in ca.chat_stream("hi there"):
            deltas.append(delta)

    assert deltas == ["Hello "]
    assert excinfo.value.partial == "Hello "
    assert excinfo.value.provider == "x"
    # Partial reply is still stored, and the trace reflects AI use.
    assert _saved_messages(stream_env) == [
        {"role": "user", "content": "hi there"},
        {"role": "assistant", "content": "Hello "},
    ]
    assert ca.LAST_CONTEXT["ai_used"] is True


def test_chat_stream_provider_error_before_delta_yields_classified(
    stream_env, monkeypatch
):
    def fake_stream(messages, temperature=None, max_tokens=None,
                    cancel_event=None):
        raise pl.ProviderError("request timeout")
        yield  # pragma: no cover - makes this a generator

    monkeypatch.setattr(ca, "llm_stream", fake_stream)
    before = stream_env.read_text()

    deltas = list(ca.chat_stream("hi there"))

    assert deltas == ["That took too long! Let's try again."]
    assert stream_env.read_text() == before
    assert ca.LAST_CONTEXT["ai_used"] is False


@pytest.mark.parametrize("question", ["", "   ", None])
def test_chat_stream_empty_question(stream_env, question):
    assert list(ca.chat_stream(question)) == [
        "I didn't catch that. Could you say it again?"
    ]
    assert _saved_messages(stream_env) == []


def test_chat_stream_llm_unavailable(stream_env, monkeypatch):
    monkeypatch.setattr(ca, "llm_chat", None)

    assert list(ca.chat_stream("hi")) == [
        "My AI service isn't available right now. Please try again later."
    ]
    assert ca.LAST_CONTEXT["ai_used"] is False


def test_chat_stream_no_provider_configured(stream_env, monkeypatch):
    class _UnavailableProvider:
        def is_available(self):
            return False

    class _EmptyRouter:
        providers = {"fake": _UnavailableProvider()}

        def status(self):
            return {}

    monkeypatch.setattr(ca, "get_router", lambda: _EmptyRouter())

    assert list(ca.chat_stream("hi")) == ["My API key isn't configured yet."]
    assert ca.LAST_CONTEXT["ai_used"] is False
    assert _saved_messages(stream_env) == []


def test_chat_stream_stream_unavailable(stream_env, monkeypatch):
    monkeypatch.setattr(ca, "llm_stream", None)

    assert list(ca.chat_stream("hi")) == [
        "My AI service isn't available right now. Please try again later."
    ]
    assert _saved_messages(stream_env) == []


def test_chat_stream_empty_reply_not_saved(stream_env, monkeypatch):
    def fake_stream(messages, temperature=None, max_tokens=None,
                    cancel_event=None):
        yield "   "

    monkeypatch.setattr(ca, "llm_stream", fake_stream)

    deltas = list(ca.chat_stream("hi there"))

    assert deltas == [
        "   ",
        "I received an empty response. Let's try again.",
    ]
    assert _saved_messages(stream_env) == []
    assert ca.LAST_CONTEXT["ai_used"] is False
