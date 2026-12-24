"""Streaming router contract: fallback before first delta, no fallback after."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import providers.llm as llm
from providers.llm import ProviderError, LLMRouter as ProviderRouter, StreamInterrupted


class _Provider:
    def __init__(self, name, chunks=None, fail=None, reply=None):
        self.name = name
        self.chunks = chunks
        self.fail = fail
        self.reply = reply
        self.calls = 0

    def is_available(self):
        return True

    def chat(self, messages, model=None, temperature=0.2, max_tokens=2048, timeout=60):
        self.calls += 1
        if self.fail:
            raise self.fail
        return self.reply or ""

    def stream(self, messages, model=None, temperature=0.2, max_tokens=2048, timeout=60):
        self.calls += 1
        if self.fail:
            raise self.fail
        for c in self.chunks or []:
            yield c


class _NoStreamProvider:
    def __init__(self, reply="whole reply"):
        self.name = "nostream"
        self.reply = reply
        self.calls = 0

    def is_available(self):
        return True

    def chat(self, messages, model=None, temperature=0.2, max_tokens=2048, timeout=60):
        self.calls += 1
        return self.reply


def _router(providers, priority):
    r = ProviderRouter()
    r.providers = providers
    r.priority = priority
    return r


def test_stream_yields_deltas_in_order():
    a = _Provider("a", chunks=["Hello ", "world"])
    router = _router({"a": a}, ["a"])
    out = list(router.chat_stream([{"role": "user", "content": "hi"}]))
    assert out == ["Hello ", "world"]


def test_stream_falls_back_before_first_delta():
    bad = _Provider("bad", fail=RuntimeError("boom"))
    good = _Provider("good", chunks=["ok"])
    router = _router({"bad": bad, "good": good}, ["bad", "good"])
    out = list(router.chat_stream([{"role": "user", "content": "hi"}]))
    assert out == ["ok"]
    assert bad.calls == 1
    assert good.calls == 1


def test_stream_no_fallback_after_first_delta():
    a = _Provider("a")

    def _bad_stream(*args, **kwargs):
        a.calls += 1
        yield "part-"
        raise RuntimeError("midstream")

    a.stream = _bad_stream
    b = _Provider("b", chunks=["should-not-run"])
    router = _router({"a": a, "b": b}, ["a", "b"])
    try:
        list(router.chat_stream([{"role": "user", "content": "hi"}]))
        assert False, "expected StreamInterrupted"
    except StreamInterrupted as e:
        assert e.partial == "part-"
        assert e.provider == "a"
    assert b.calls == 0


def test_provider_without_stream_yields_single_chunk():
    router = _router({"nostream": _NoStreamProvider("hello")}, ["nostream"])
    out = list(router.chat_stream([{"role": "user", "content": "hi"}]))
    assert out == ["hello"]


def test_chat_still_works():
    # Regression: existing chat() path unchanged.
    a = _Provider("a", reply="ok")
    router = _router({"a": a}, ["a"])
    assert router.chat([{"role": "user", "content": "hi"}]) == "ok"
