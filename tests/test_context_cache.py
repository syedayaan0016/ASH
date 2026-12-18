"""Tests for the mtime-keyed file cache in core.context (token efficiency)."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.context import (
    MtimeFileCache,
    file_cache_stats,
    reset_file_cache_stats,
)


def test_cache_hit_and_miss(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("one")
    calls = []
    cache = MtimeFileCache(max_entries=4)

    def loader():
        calls.append(1)
        return path.read_text()

    assert cache.get_or_load(path, loader) == "one"
    assert cache.get_or_load(path, loader) == "one"
    assert len(calls) == 1  # second read served from cache


def test_cache_invalidates_on_mtime_change(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("one")
    cache = MtimeFileCache(max_entries=4)
    assert cache.get_or_load(path, lambda: path.read_text()) == "one"

    path.write_text("two")
    # Ensure a distinct mtime even on coarse filesystems.
    stamp = time.time() + 1
    os.utime(path, (stamp, stamp))
    assert cache.get_or_load(path, lambda: path.read_text()) == "two"


def test_cache_invalidate_explicit(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("one")
    cache = MtimeFileCache(max_entries=4)
    assert cache.get_or_load(path, lambda: path.read_text()) == "one"
    cache.invalidate(path)
    path.write_text("two")  # changed content, same-size possible
    assert cache.get_or_load(path, lambda: path.read_text()) == "two"


def test_missing_file_is_not_cached(tmp_path):
    path = tmp_path / "absent.json"
    calls = []
    cache = MtimeFileCache(max_entries=4)

    def loader():
        calls.append(1)
        return "default"

    assert cache.get_or_load(path, loader) == "default"
    assert cache.get_or_load(path, loader) == "default"
    assert len(calls) == 2  # no file -> no stamp -> loader each time


def test_stats_counters(tmp_path):
    reset_file_cache_stats()
    path = tmp_path / "state.json"
    path.write_text("x")
    cache = MtimeFileCache(max_entries=4)
    cache.get_or_load(path, lambda: path.read_text())
    cache.get_or_load(path, lambda: path.read_text())
    stats = file_cache_stats()
    assert stats["hits"] >= 1
    assert stats["misses"] >= 1
    reset_file_cache_stats()
    assert file_cache_stats() == {"hits": 0, "misses": 0}


def test_max_entries_bound(tmp_path):
    # The cache enforces a floor of 8 entries.
    cache = MtimeFileCache(max_entries=2)
    assert cache._max_entries == 8
    for index in range(12):
        path = tmp_path / f"f{index}.json"
        path.write_text(str(index))
        cache.get_or_load(path, lambda p=path: p.read_text())
    assert len(cache._entries) <= cache._max_entries
