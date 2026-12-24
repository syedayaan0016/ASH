"""Context reuse and provider-supported caching.

ContextReuseCache stores previously built context blocks keyed by a stable
query hash so repeated identical tasks don't re-fetch or re-compress content.
It also records provider-reported cached-input tokens (where a provider
exposes them) so the dashboard can show cache effectiveness.

Entries carry a TTL and are invalidated explicitly (e.g. after a repo index
refresh) so cached information never goes stale silently.
"""

from __future__ import annotations

import functools
import hashlib
import logging
import threading
import time

logger = logging.getLogger("ash.token_optimizer.cache")

DEFAULT_TTL_SECONDS = 30 * 60  # 30 minutes


def _synchronized(method):
    """Serialize access: the shared cache is used from server threads."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


def _stable_hash(*parts):
    h = hashlib.sha256()
    for part in parts:
        if part is None:
            continue
        h.update(str(part).encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


class ContextReuseCache:
    """TTL cache of context blocks and provider responses.

    ``get`` returns a cached value only if not expired; ``put`` stores with a
    TTL. ``invalidate`` clears entries for a source (used when a repository is
    re-indexed so stale context cannot be served).
    """

    def __init__(self, ttl_seconds=DEFAULT_TTL_SECONDS, max_entries=256):
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._entries = {}
        self._order = []
        self.hits = 0
        self.misses = 0
        self._lock = threading.RLock()

    def _key(self, *parts):
        return _stable_hash(*parts)

    @_synchronized
    def get(self, *parts):
        key = self._key(*parts)
        entry = self._entries.get(key)
        if entry is None:
            self.misses += 1
            return None
        if time.time() - entry["at"] > self.ttl_seconds:
            self._remove(key)
            self.misses += 1
            return None
        # Touch for LRU.
        try:
            self._order.remove(key)
        except ValueError:
            pass
        self._order.append(key)
        self.hits += 1
        return entry["value"]

    @_synchronized
    def put(self, value, *parts):
        key = self._key(*parts)
        if key in self._entries:
            self._entries[key] = {"value": value, "at": time.time()}
            return
        if len(self._entries) >= self.max_entries:
            self._evict()
        self._entries[key] = {"value": value, "at": time.time()}
        self._order.append(key)

    @_synchronized
    def invalidate(self, source_prefix=None):
        if source_prefix is None:
            self._entries.clear()
            self._order.clear()
            return
        for key in list(self._entries):
            if key.startswith(source_prefix):
                self._remove(key)

    def _remove(self, key):
        self._entries.pop(key, None)
        try:
            self._order.remove(key)
        except ValueError:
            pass

    def _evict(self):
        if not self._order:
            return
        self._remove(self._order.pop(0))

    @_synchronized
    def stats(self):
        total = self.hits + self.misses
        hit_rate = (self.hits / total * 100) if total else 0.0
        return {
            "entries": len(self._entries),
            "max_entries": self.max_entries,
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate_percent": round(hit_rate, 2),
        }

    @_synchronized
    def reset_stats(self):
        self.hits = 0
        self.misses = 0


# One process-wide reuse cache: the HTTP dashboard and the optimized chat
# path must observe and clear the same entries, not a throwaway instance.
DEFAULT_CACHE = ContextReuseCache()


class TokenCacheEffectiveness:
    """Computes cache-effectiveness metrics from the tracker snapshot."""

    @staticmethod
    def compute(snapshot):
        providers = (snapshot or {}).get("providers", {})
        total_requests = 0
        total_cached = 0
        total_input = 0
        total_output = 0
        per_provider = {}
        for pid, entry in providers.items():
            requests = entry.get("requests", 0)
            cached = entry.get("cached_input_tokens", 0)
            inp = entry.get("input_tokens", 0)
            out = entry.get("output_tokens", 0)
            total_requests += requests
            total_cached += cached
            total_input += inp
            total_output += out
            per_provider[pid] = {
                "requests": requests,
                "cached_input_tokens": cached,
                "input_tokens": inp,
                "output_tokens": out,
                "cache_ratio_percent": round(
                    (cached / inp * 100) if inp else 0.0, 2),
            }
        total_tokens = total_input + total_output
        return {
            "total_requests": total_requests,
            "total_cached_input_tokens": total_cached,
            "total_input_tokens": total_input,
            "total_output_tokens": total_output,
            "total_tokens": total_tokens,
            "cache_ratio_percent": round(
                (total_cached / total_input * 100) if total_input else 0.0,
                2),
            "per_provider": per_provider,
        }
