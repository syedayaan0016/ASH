"""Tests for core.token_optimizer: estimator, tracker, selector, cache,
reporter, fallback. No live provider calls.
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.token_optimizer.estimator import (
    estimate_tokens, estimate_messages, estimate_chat_prompt, chars_per_token,
)
from core.token_optimizer.tracker import TokenUsageTracker
from core.token_optimizer.selector import ModelSelector, SelectionError, task_policy
from core.token_optimizer.cache import ContextReuseCache, TokenCacheEffectiveness
from core.token_optimizer.reporter import TokenReporter, BenchmarkRecorder
from core.token_optimizer.fallback import OptimizedRouter


# ---------------------------------------------------------------- estimator

def test_estimate_tokens_provider_factors():
    assert estimate_tokens("hello world", "groq", "llama-3.3-70b-versatile") == \
        estimate_tokens("hello world", "groq")
    assert chars_per_token("groq", "llama-3.3-70b-versatile") == 3.5
    assert chars_per_token("anthropic", "claude-3-5-haiku-20241022") == 3.6
    assert chars_per_token("unknown-provider") == 4.0


def test_estimate_messages_overhead():
    msgs = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "yo"}]
    total = estimate_messages(msgs, "groq")
    assert total > 0
    # each message adds ~4 overhead; "hi"//3.5=1, "yo"//3.5=1, +8 overhead = 10


def test_estimate_chat_prompt():
    total = estimate_chat_prompt("system", [{"role": "user", "content": "q"}],
                                 "question", "groq")
    assert total > 0


# ---------------------------------------------------------------- tracker

def test_tracker_record_and_summary(tmp_path, monkeypatch):
    from providers import quota as qmod
    qfile = tmp_path / "quota.json"
    monkeypatch.setattr(qmod, "_quota_file", lambda: qfile, raising=False)
    tracker = TokenUsageTracker()
    tracker.record("groq", input_tokens=100, output_tokens=50,
                   cached_input_tokens=20, status="success")
    entry = tracker.usage("groq")
    assert entry["input_tokens"] == 100
    assert entry["output_tokens"] == 50
    assert entry["cached_input_tokens"] == 20
    assert entry["requests"] == 1
    summary = tracker.provider_summary("groq")
    assert summary["total_tokens"] == 150
    assert summary["cached_input_tokens"] == 20


def test_tracker_extract_usage_openai_style():
    tracker = TokenUsageTracker.__new__(TokenUsageTracker)
    captured = {}
    def fake_record(provider_id, input_tokens=None, output_tokens=None,
                    cached_input_tokens=None, status="success"):
        captured.update(input_tokens=input_tokens, output_tokens=output_tokens,
                        cached_input_tokens=cached_input_tokens)
    tracker.record = fake_record
    data = {"usage": {"prompt_tokens": 10, "completion_tokens": 5,
                      "cached_input_tokens": 2}}
    result = tracker.record_from_provider_response("groq", data)
    assert result == (10, 5, 2)
    assert captured["input_tokens"] == 10


# ---------------------------------------------------------------- selector

def _router_with(names_and_privacy):
    from providers.llm import LLMRouter
    providers = []
    for name, privacy in names_and_privacy:
        p = MagicMock()
        p.name = name
        p.privacy = privacy
        p.free_tier = True
        p.models = ("model-1",)
        p.is_available.return_value = True
        providers.append(p)
    router = LLMRouter(priority=[p.name for p in providers], providers=providers)
    router.providers = {p.name: p for p in providers}
    return router


def test_selector_prefers_free_local():
    router = _router_with([("ollama", "local"), ("groq", "public")])
    sel = ModelSelector(router)
    provider, model, reason = sel.select("local_only", require_local=True)
    assert provider == "ollama"


def test_selector_raises_when_none_eligible():
    router = _router_with({})
    sel = ModelSelector(router)
    try:
        sel.select("chat")
        assert False
    except SelectionError:
        pass


def test_task_policy():
    assert task_policy("chat")["capabilities"] == ("chat",)
    assert task_policy("unknown") == task_policy("chat")


# ---------------------------------------------------------------- cache

def test_context_reuse_cache_hit_miss_ttl(monkeypatch):
    import time
    real = time.time
    cache = ContextReuseCache(ttl_seconds=1, max_entries=10)
    try:
        t = [real()]
        monkeypatch.setattr(time, "time", lambda: t[0])
        assert cache.get("a") is None
        cache.put("value-1", "a")
        assert cache.get("a") == "value-1"
        stats = cache.stats()
        assert stats["hits"] == 1 and stats["misses"] == 1
        t[0] = real() + 2
        assert cache.get("a") is None  # expired
    finally:
        monkeypatch.undo()


def test_cache_effectiveness_compute():
    snap = {
        "providers": {
            "groq": {"requests": 5, "cached_input_tokens": 50,
                     "input_tokens": 100, "output_tokens": 50},
            "ollama": {"requests": 2, "cached_input_tokens": 0,
                       "input_tokens": 0, "output_tokens": 0},
        },
    }
    eff = TokenCacheEffectiveness.compute(snap)
    assert eff["cache_ratio_percent"] == 50.0
    assert eff["per_provider"]["groq"]["cache_ratio_percent"] == 50.0


# ---------------------------------------------------------------- reporter

def test_reporter_usage_report(tmp_path, monkeypatch):
    from providers import quota as qmod
    qfile = tmp_path / "quota2.json"
    monkeypatch.setattr(qmod, "_quota_file", lambda: qfile, raising=False)
    tracker = TokenUsageTracker()
    tracker.record("groq", input_tokens=100, output_tokens=50, status="success")
    reporter = TokenReporter(tracker)
    report = reporter.usage_report()
    assert "groq" in report["providers"]
    assert report["providers"]["groq"]["input_tokens"] == 100
    assert report["totals"]["total_tokens"] == 150
    assert "cache_effectiveness" in report


def test_savings_report_estimate():
    reporter = TokenReporter()
    baseline = {"totals": {"total_tokens": 1000, "estimated_usd": 0.10}}
    current = {"totals": {"total_tokens": 700, "estimated_usd": 0.07}}
    savings = reporter.savings_report(baseline, current)
    assert savings["tokens_saved_estimate"] == 300
    assert savings["savings_percent_estimate"] == 30.0
    assert "estimate" in savings["label"]


def test_benchmark_compare():
    bench = BenchmarkRecorder()
    bench.record("before", tokens=1000, requests=10, cost_usd=0.10)
    bench.record("after", tokens=700, requests=7, cost_usd=0.07)
    comp = bench.compare("before", "after")
    assert comp["tokens_saved_estimate"] == 300
    assert comp["cost_saved_estimate_usd"] == 0.03


# ---------------------------------------------------------------- fallback (mocks provider calls)

def test_optimized_router_returns_result_on_success(monkeypatch):
    from providers.llm import LLMRouter
    router = LLMRouter(priority=["groq"], providers=[])
    router.providers = {}
    # Monkeypatch the selector to return groq, and llm_chat to return text.
    sel = MagicMock()
    sel.select.return_value = ("groq", "llama-3.3-70b-versatile", "reason")
    opt = OptimizedRouter(router=router, selector=sel)
    monkeypatch.setattr(opt, "_selector", sel)
    with patch("core.token_optimizer.fallback.llm_chat", return_value="hello"):
        result = opt.chat([{"role": "user", "content": "hi"}],
                          question="hi", system_prompt="sys")
    assert result.ok
    assert result.text == "hello"
    assert result.provider == "groq"


def test_optimized_router_selection_error():
    from providers.llm import LLMRouter
    router = LLMRouter(priority=[], providers=[])
    router.providers = {}
    sel = MagicMock()
    sel.select.side_effect = SelectionError("no providers")
    opt = OptimizedRouter(router=router, selector=sel)
    result = opt.chat([{"role": "user", "content": "hi"}])
    assert result.ok is False
    assert result.error == "no providers"


def test_optimized_router_provider_error_degrades_instead_of_raising():
    from providers.llm import LLMRouter, ProviderError
    router = LLMRouter(priority=["groq"], providers=[])
    router.providers = {}
    sel = MagicMock()
    sel.select.return_value = ("groq", "m", "reason")
    opt = OptimizedRouter(router=router, selector=sel)
    with patch("core.token_optimizer.fallback.llm_chat",
               side_effect=ProviderError("rate limited")):
        result = opt.chat([{"role": "user", "content": "hi"}], question="hi")
    assert result.ok is False
    assert "rate limited" in result.error


def test_selector_require_local_fails_closed_without_local_provider():
    router = _router_with([("groq", "public")])
    sel = ModelSelector(router)
    try:
        sel.select("chat", require_local=True)
        assert False, "a cloud provider must not satisfy require_local"
    except SelectionError as error:
        assert "local" in str(error).lower()


def test_optimized_router_fallback_respects_require_local(monkeypatch):
    from providers.llm import LLMRouter, ProviderError
    local = MagicMock()
    local.name = "ollama"
    local.privacy = "local"
    local.is_available.return_value = True
    local.models = ("m",)
    cloud = MagicMock()
    cloud.name = "groq"
    cloud.privacy = "public"
    cloud.is_available.return_value = True
    cloud.models = ("m",)
    router = LLMRouter(priority=["ollama", "groq"], providers=[local, cloud])
    router.providers = {"ollama": local, "groq": cloud}
    sel = MagicMock()
    sel.select.return_value = ("ollama", "m", "local")
    opt = OptimizedRouter(router=router, selector=sel)
    calls = []
    def fake_chat(messages, **kwargs):
        calls.append(kwargs.get("provider"))
        raise ProviderError("local down")
    with patch("core.token_optimizer.fallback.llm_chat", side_effect=fake_chat):
        result = opt.chat([{"role": "user", "content": "hi"}], question="hi",
                          require_local=True)
    assert result.ok is False
    assert calls == ["ollama"], "must not fall back to a hosted provider"


def test_optimized_router_sends_the_system_prompt():
    from providers.llm import LLMRouter
    router = LLMRouter(priority=["groq"], providers=[])
    router.providers = {}
    sel = MagicMock()
    sel.select.return_value = ("groq", "m", "reason")
    opt = OptimizedRouter(router=router, selector=sel)
    captured = {}

    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return "ok"

    with patch("core.token_optimizer.fallback.llm_chat", side_effect=fake_chat):
        result = opt.chat([{"role": "user", "content": "hi"}],
                          question="hi", system_prompt="be brief")
    assert result.ok
    assert captured["messages"][0] == {"role": "system", "content": "be brief"}
    assert captured["messages"][1] == {"role": "user", "content": "hi"}


def test_reuse_cache_is_thread_safe():
    from concurrent.futures import ThreadPoolExecutor
    cache = ContextReuseCache(max_entries=8)

    def work(worker):
        for step in range(50):
            cache.put(f"value-{worker}-{step}", f"source-{worker}", str(step))
            cache.get(f"source-{worker}", str((step * 7) % 50))
            cache.stats()

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(work, range(8)))
    assert len(cache._entries) <= 8
    assert len(cache._order) == len(cache._entries)
