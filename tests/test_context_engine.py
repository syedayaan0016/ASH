"""Tests for core.context_engine: limits, cache, dedup, compression,
ContextBuilder. No network calls.
"""

import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.context_engine import (
    ContextLimit, ContextEntry, ContextCache, ContextBuilder,
    deduplicate, compress_entries, DEFAULT_CACHE,
)
from core.token_optimizer.cache import ContextReuseCache


def test_context_limit_defaults_and_env(monkeypatch):
    monkeypatch.setenv("ASH_CONTEXT_MAX_TOKENS", "500")
    monkeypatch.setenv("ASH_CONTEXT_MAX_FILES", "3")
    monkeypatch.setenv("ASH_CONTEXT_MAX_FILE_CHARS", "100")
    limit = ContextLimit()
    assert limit.max_tokens == 500
    assert limit.max_files == 3
    assert limit.max_file_chars == 100


def test_dedup_removes_duplicate_hashes():
    e1 = ContextEntry("a", "hello world")
    e2 = ContextEntry("b", "hello world")  # same content -> same hash
    e3 = ContextEntry("c", "different content")
    out = deduplicate([e1, e2, e3])
    assert len(out) == 2
    assert out[0] is e1
    assert out[1] is e3


def test_compress_entries_respects_budget():
    e1 = ContextEntry("a", "x" * 400)   # ~100 tokens
    e2 = ContextEntry("b", "y" * 400)   # ~100 tokens
    e3 = ContextEntry("c", "z" * 400)   # ~100 tokens
    limit = ContextLimit(max_tokens=250, max_files=10, max_file_chars=1000)
    kept, dropped, total = compress_entries([e1, e2, e3], limit)
    assert len(kept) == 2
    assert dropped == 1
    assert total <= 250


def test_compress_truncates_long_file():
    e = ContextEntry("a", "x" * 5000)
    limit = ContextLimit(max_tokens=10000, max_files=10, max_file_chars=1000)
    kept, dropped, total = compress_entries([e], limit)
    assert len(kept) == 1
    assert dropped == 0
    # truncated at max_file_chars plus newline ellipsis (1000 + 1 + 3 = 1004)
    assert len(kept[0].content) == 1004
    assert kept[0].content.endswith("\n...")


def test_context_cache_put_get_evict():
    cache = ContextCache(max_entries=2)
    cache.put("src:a", "v1", "content-a")
    cache.put("src:b", "v2", "content-b")
    assert cache.get("src:a", "v1") == "content-a"
    cache.put("src:c", "v3", "content-c")  # evicts src:b (LRU)
    assert cache.get("src:b", "v2") is None


def test_context_reuse_cache_ttl():
    import time
    real_time = time.time
    cache = ContextReuseCache(ttl_seconds=1, max_entries=10)
    try:
        time.time = lambda: real_time()
        cache.put("value-1", "a")
        assert cache.get("a") == "value-1"
        time.time = lambda: real_time() + 2
        assert cache.get("a") is None  # expired
    finally:
        time.time = real_time


def test_cache_invalidate_by_source():
    cache = ContextCache()
    cache.put("github:x#p", "v1", "c1", metadata={"sha": "s1"})
    cache.put("github:y#q", "v2", "c2", metadata={"sha": "s2"})
    assert cache.get("github:x#p", "v1") == "c1"
    cache.invalidate("github:x#p")
    assert cache.get("github:x#p", "v1") is None
    assert cache.get("github:y#q", "v2") == "c2"


def test_context_builder_from_repository_mocks_fetch():
    import core.context_engine as ce_mod
    called = {}

    class FakeRetriever:
        def __init__(self, full_name):
            self.full_name = full_name
        def search(self, query, limit=20, extension=None):
            return [
                {"path": "src/a.py", "sha": "sha1", "size": 10,
                 "extension": ".py", "score": 5, "indexable": True},
                {"path": "src/b.py", "sha": "sha2", "size": 10,
                 "extension": ".py", "score": 3, "indexable": True},
            ]
        def fetch_content(self, path, ref=None):
            called[path] = True
            return {"text": f"content of {path}", "sha": "sha"}

    with patch.object(ce_mod, "CodeRetriever", FakeRetriever):
        builder = ContextBuilder(
            limit=ContextLimit(max_tokens=1000, max_files=5))
        entries = builder.from_repository("octocat/Hello-World", "query")
    assert len(entries) == 2
    assert set(called) == {"src/a.py", "src/b.py"}


def test_context_builder_build_text():
    builder = ContextBuilder(
        limit=ContextLimit(max_tokens=10000, max_files=10))
    entries = [
        ContextEntry("github:o/r#src/a.py", "print('a')"),
        ContextEntry("github:o/r#src/b.py", "print('b')"),
    ]
    out = builder.build(entries)
    assert "### Source: github:o/r#src/a.py" in out["text"]
    assert "print('a')" in out["text"]
    assert "print('b')" in out["text"]
    assert out["files_included"] == 2
    assert out["tokens"] > 0


def test_default_cache_singleton():
    assert DEFAULT_CACHE is not None
    assert DEFAULT_CACHE.stats()["entries"] >= 0


def test_context_builder_never_fetches_secret_files():
    import core.context_engine as ce_mod
    fetched = []

    class FakeRetriever:
        def __init__(self, full_name):
            pass

        def search(self, query, limit=20, extension=None):
            return [
                {"path": ".env", "sha": "s0", "size": 10, "extension": "",
                 "score": 9, "indexable": True},
                {"path": "keys/server.pem", "sha": "s1", "size": 10,
                 "extension": ".pem", "score": 8, "indexable": True},
                {"path": "src/a.py", "sha": "s2", "size": 10,
                 "extension": ".py", "score": 3, "indexable": True},
            ]

        def fetch_content(self, path, ref=None):
            fetched.append(path)
            return {"text": "SECRET=1", "sha": "sha"}

    with patch.object(ce_mod, "CodeRetriever", FakeRetriever):
        entries = ContextBuilder(
            limit=ContextLimit(max_tokens=1000, max_files=5)
        ).from_repository("o/r", "q")
    assert fetched == ["src/a.py"]
    assert [entry.source for entry in entries] == ["github:o/r#src/a.py"]
