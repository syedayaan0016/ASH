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