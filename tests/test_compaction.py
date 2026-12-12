import os

import pytest

from core.compaction import (
    compact_history,
    estimate_tokens,
    messages_tokens,
    summarize_exchanges,
)
from core.relevance import build_exchanges


def exchange(question, answer):
    return [
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer},
    ]


def test_estimate_tokens_is_character_heuristic():
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("a" * 400) == 100
    assert estimate_tokens(None) == 0


def test_messages_tokens_sums_content():
    messages = [
        {"role": "user", "content": "a" * 40},
        {"role": "assistant", "content": "b" * 80},
    ]
    assert messages_tokens(messages) == 30


def test_short_history_is_untouched():
    messages = exchange("hello", "hi there")
    result = compact_history(messages, max_tokens=1000)
    assert result["messages"] == messages
    assert result["summary"] == ""
    assert result["dropped_exchanges"] == 0


def test_compaction_keeps_recent_exchanges_whole():
    messages = (
        exchange("old question about light " + "o" * 800, "old answer " + "o" * 800)
        + exchange("middle question", "middle answer")
        + exchange("newest question", "newest answer")
    )
    result = compact_history(messages, max_tokens=200, keep_recent=2)
    assert result["dropped_exchanges"] >= 1
    kept = result["messages"]
    # The two newest exchanges survive verbatim and in order.
    assert kept[-4:] == messages[-4:]
    # Never starts with an orphan assistant reply.
    assert kept[0]["role"] == "user"
    # A summary exists for the dropped exchange.
    assert result["summary"]
    assert "old question" in result["summary"].lower()


def test_compaction_never_splits_a_pair():
    messages = exchange("x" * 800, "y" * 800)
    result = compact_history(messages, max_tokens=200, keep_recent=1)
    roles = [m["role"] for m in result["messages"]]
    assert roles == ["user", "assistant"]


def test_compaction_handles_orphan_and_garbage_input():
    messages = [
        {"role": "assistant", "content": "orphan"},
        {"role": "tool", "content": "ignored"},
        {"role": "user", "content": "real question"},
    ]
    result = compact_history(messages, max_tokens=1000)
    assert all(m["role"] in ("user", "assistant") for m in result["messages"])


def test_compaction_respects_token_budget():
    messages = []
    for index in range(10):
        messages += exchange(f"question {index} " + "q" * 200, "a" * 200)
    result = compact_history(messages, max_tokens=300, keep_recent=1)
    assert result["estimated_tokens_after"] <= 300
    assert result["estimated_tokens_before"] > result["estimated_tokens_after"]


def test_compaction_budget_from_environment(monkeypatch):
    monkeypatch.setenv("ASH_CONTEXT_BUDGET", "250")
    messages = []
    for index in range(6):
        messages += exchange("q" * 300, "a" * 300)
    result = compact_history(messages, keep_recent=1)
    assert result["estimated_tokens_after"] <= 250


def test_summary_is_capped():
    exchanges = build_exchanges(
        [
            {"role": "user", "content": f"question {i} " + "z" * 300}
            for i in range(20)
        ]
    )
    summary = summarize_exchanges(exchanges, max_chars=500)
    assert len(summary) <= 500 + 10
    assert summary.endswith("...") or len(summary.splitlines()) <= 20


def test_compaction_is_deterministic():
    messages = []
    for index in range(5):
        messages += exchange(f"q{index} " + "x" * 100, "y" * 100)
    first = compact_history(messages, max_tokens=200)
    second = compact_history(messages, max_tokens=200)
    assert first == second
