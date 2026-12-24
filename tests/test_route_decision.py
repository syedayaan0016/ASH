"""Tests for the pure RouteDecision routing scorer (audit §6 design)."""
from __future__ import annotations

import pytest

from providers.routing import (
    ProviderFact,
    RouteDecision,
    route,
    score_provider,
    task_requirements,
)


def _fact(capabilities=None, free_tier=True, health="healthy",
          latency_seconds=0.0, quota_headroom=True):
    return ProviderFact(
        capabilities=dict(capabilities or {"chat": True}),
        free_tier=free_tier,
        health=health,
        latency_seconds=latency_seconds,
        quota_headroom=quota_headroom,
    )


def test_task_requirements_category_mapping():
    assert task_requirements({"category": "conversation"}) == ("chat",)
    assert task_requirements({"category": "coding"}) == ("chat",)
    assert task_requirements({"category": "research"}) == ("chat",)
    assert task_requirements({"category": "planning"}) == ("chat",)
    assert task_requirements({"category": "reasoning"}) == ("chat", "long_context")
    assert task_requirements({"category": "summarization"}) == (
        "chat", "long_context",
    )
    assert task_requirements({"category": "offline"}) == ("local",)


def test_task_requirements_explicit_override():
    task = {"category": "conversation", "required_capabilities": ("chat", "json")}
    assert task_requirements(task) == ("chat", "json")


def test_task_requirements_rejects_unknown_category():
    with pytest.raises(ValueError):
        task_requirements({"category": "nonsense"})


def test_task_requirements_rejects_non_mapping():
    with pytest.raises(TypeError):
        task_requirements("conversation")


def test_score_formula_full_match_healthy_free_fast():
    fact = _fact(capabilities={"chat": True}, latency_seconds=0.5)
    score, matched, total = score_provider(
        ("chat",), fact
    )
    # 1.0 * 4 + 2 (free) + 2 (healthy) + 2 (quota headroom) - 0.5
    assert (score, matched, total) == (9.5, 1, 1)


def test_score_formula_caps_latency_penalty():
    fact = _fact(capabilities={"chat": True}, latency_seconds=5.0)
    score, _, _ = score_provider(("chat",), fact)
    # penalty is capped at 1.0
    assert score == 4.0 + 2.0 + 2.0 + 2.0 - 1.0


def test_score_formula_partial_capability_match():
    fact = _fact(capabilities={"chat": True})
    score, matched, total = score_provider(
        ("chat", "long_context"), fact
    )
    assert (matched, total) == (1, 2)
    # 0.5 * 4 + 2 (free) + 2 (healthy) + 2 (quota headroom) - 0.0
    assert score == 8.0


def test_score_formula_no_required_capabilities():
    fact = _fact()
    score, matched, total = score_provider((), fact)
    assert (score, matched, total) == (10.0, 0, 0)


def test_route_selects_highest_score():
    facts = {
        "slow": _fact(capabilities={"chat": True}, latency_seconds=0.9),
        "fast": _fact(capabilities={"chat": True}, latency_seconds=0.1),
    }
    decision = route({"category": "conversation"}, ["slow", "fast"], facts)
    assert isinstance(decision, RouteDecision)
    assert decision.selected == "fast"
    assert decision.fallbacks == ["slow"]
    assert decision.paid_fallback == "disabled"
    assert any("fast" in reason for reason in decision.reasons)


def test_route_tie_keeps_first_candidate():
    facts = {
        "a": _fact(capabilities={"chat": True}),
        "b": _fact(capabilities={"chat": True}),
    }
    decision = route({"category": "conversation"}, ["a", "b"], facts)
    assert decision.selected == "a"
    assert decision.fallbacks == ["b"]


def test_route_never_selects_paid_provider():
    facts = {
        "paid": _fact(capabilities={"chat": True}, free_tier=False),
        "free": _fact(capabilities={"chat": True}),
    }
    decision = route({"category": "conversation"}, ["paid", "free"], facts)
    assert decision.selected == "free"
    assert decision.paid_fallback == "disabled"
    assert any("paid" in reason for reason in decision.reasons)


def test_route_no_selectable_provider():
    facts = {
        "paid": _fact(capabilities={"chat": True}, free_tier=False),
    }
    decision = route({"category": "conversation"}, ["paid"], facts)
    assert decision.selected is None
    assert decision.fallbacks == ["paid"]
    assert any("paid" in reason for reason in decision.reasons)


def test_route_trusts_candidate_eligibility():
    # image_understanding requires "vision", which no provider declares,
    # so the existing eligibility filters would exclude every candidate
    # before route() is called.
    decision = route({"category": "image_understanding"}, [], {})
    assert decision.selected is None
    assert decision.reasons == ["no candidates"]


def test_route_no_candidates():
    decision = route({"category": "conversation"}, [], {})
    assert decision.selected is None
    assert decision.fallbacks == []
    assert decision.reasons == ["no candidates"]


def test_route_decision_has_no_key_or_prompt_text():
    facts = {
        "a": _fact(capabilities={"chat": True}),
    }
    decision = route({"category": "conversation"}, ["a"], facts)
    for value in (decision.selected, *decision.reasons, *decision.fallbacks):
        assert not isinstance(value, str) or not any(
            token in value for token in ("sk-", "api_key", "prompt")
        )
    assert set(vars(decision)) == {
        "selected", "reasons", "fallbacks", "paid_fallback"
    }
