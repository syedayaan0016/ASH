"""Tests for core.relevance."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.relevance import get_keywords, build_exchanges, select_relevant_history, is_code_like


def test_get_keywords_removes_stopwords():
    kws = get_keywords("the quick brown fox")
    assert "quick" in kws
    assert "the" not in kws


def test_build_exchanges_pairs():
    msgs = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
        {"role": "user", "content": "bye"},
    ]
    ex = build_exchanges(msgs)
    assert len(ex) == 2
    assert ex[0][0]["role"] == "user"


def test_select_relevant_history_empty():
    assert select_relevant_history([], "q") == []


def test_select_relevant_history_returns_list():
    msgs = [
        {"role": "user", "content": "Python decorators"},
        {"role": "assistant", "content": "Decorators wrap functions"},
    ]
    res = select_relevant_history(msgs, "decorators")
    assert isinstance(res, list)
    assert len(res) <= 8


def test_is_code_like():
    assert is_code_like("import os\ndef f():\n    pass") is True
    assert is_code_like("hello world") is False

def test_select_relevant_history_is_chronological():
    msgs = [
        {"role": "user", "content": "python decorators basics"},
        {"role": "assistant", "content": "basics reply"},
        {"role": "user", "content": "python decorators advanced"},
        {"role": "assistant", "content": "advanced reply"},
        {"role": "user", "content": "lunch plans"},
        {"role": "assistant", "content": "lunch reply"},
    ]
    res = select_relevant_history(msgs, "python decorators", max_messages=4)
    contents = [m["content"] for m in res]
    assert contents == sorted(
        contents,
        key=lambda c: [m["content"] for m in msgs].index(c),
    )


def test_select_relevant_history_never_starts_with_assistant():
    msgs = [
        {"role": "user", "content": "python decorators one"},
        {"role": "assistant", "content": "reply one"},
        {"role": "user", "content": "python decorators two"},
        {"role": "assistant", "content": "reply two"},
        {"role": "user", "content": "python decorators three"},
    ]
    res = select_relevant_history(msgs, "python decorators", max_messages=2)
    assert res
    assert res[0]["role"] == "user"
    assert len(res) <= 2


def test_select_relevant_history_keeps_exchanges_whole():
    msgs = [
        {"role": "user", "content": "alpha"},
        {"role": "assistant", "content": "alpha reply"},
        {"role": "user", "content": "beta"},
        {"role": "assistant", "content": "beta reply"},
    ]
    res = select_relevant_history(msgs, "alpha beta", max_messages=3)
    assert len(res) % 2 == 0 or res[-1]["role"] == "user"
    roles = [m["role"] for m in res]
    assert roles == ["user", "assistant"] or roles == ["user", "assistant", "user", "assistant"]
