"""Smart Context Engine: context selection, dedup, compression and caching.

Layers on top of Repository Intelligence and the existing conversation
compaction (``core.compaction``) to build bounded, relevant context for AI
calls without sending entire repositories.

Design (phone-friendly):
  * Select relevant files/symbols per task.
  * Deduplicate overlapping content.
  * Compress to a token budget.
  * Cache retrieved context with staleness detection (mtime + SHA).
  * Configurable limits; never sends whole repositories to a provider.
"""

from __future__ import annotations

import functools
import hashlib
import logging
import os
import threading
import time

from core.compaction import estimate_tokens
from core.repo_intel.indexer import is_secret_like
from core.repo_intel.retriever import CodeRetriever

logger = logging.getLogger("ash.context_engine")

def _synchronized(method):
    """Serialize access: DEFAULT_CACHE is shared by server threads."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


DEFAULT_CONTEXT_LIMIT_TOKENS = 1500
MAX_CONTEXT_FILES = 10
MAX_CONTEXT_FILE_CHARS = 1200


def _content_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class ContextLimit:
    """Configurable context limits for the smart context engine."""

    def __init__(self, max_tokens=None, max_files=None, max_file_chars=None):
        self.max_tokens = int(os.getenv("ASH_CONTEXT_MAX_TOKENS",
                                        str(max_tokens or DEFAULT_CONTEXT_LIMIT_TOKENS)))
        self.max_files = int(os.getenv("ASH_CONTEXT_MAX_FILES",
                                       str(max_files or MAX_CONTEXT_FILES)))
        self.max_file_chars = int(os.getenv("ASH_CONTEXT_MAX_FILE_CHARS",
                                            str(max_file_chars or MAX_CONTEXT_FILE_CHARS)))

    def __repr__(self):
        return (f"ContextLimit(max_tokens={self.max_tokens}, "
                f"max_files={self.max_files}, "
                f"max_file_chars={self.max_file_chars})")


class ContextEntry:
    """One piece of context with provenance and staleness metadata."""

    def __init__(self, source, content, tokens=None, metadata=None):
        self.source = source            # e.g. "github:owner/repo/path"
        self.content = content
        self.tokens = tokens if tokens is not None else estimate_tokens(content)
        self.metadata = metadata or {}
        self.retrieved_at = time.time()
        self.content_hash = _content_hash(content)

    def to_dict(self):
        return {
            "source": self.source,
            "tokens": self.tokens,
            "content_hash": self.content_hash,
            "retrieved_at": self.retrieved_at,
            "metadata": self.metadata,
            "content": self.content,
        }


class ContextCache:
    """In-memory cache of context entries keyed by source + version.

    ``version`` is an opaque version string (e.g. a Git blob SHA). If the
    version matches the cached entry, the content is still fresh and is
    returned without re-fetching. Entries are evicted LRU-style when the
    cache is over capacity.
    """

    def __init__(self, max_entries=128):
        self.max_entries = max_entries
        self._entries = {}   # key -> ContextEntry
        self._order = []     # insertion order for LRU-like eviction
        self._lock = threading.RLock()

    def _key(self, source, version):
        return f"{source}::{version}"

    @_synchronized
    def get(self, source, version):
        entry = self._entries.get(self._key(source, version))
        if entry is None:
            return None
        # Touch for LRU.
        try:
            self._order.remove(entry_key := self._key(source, version))
        except ValueError:
            entry_key = self._key(source, version)
        self._order.append(entry_key)
        return entry.content

    @_synchronized
    def put(self, source, version, content, tokens=None, metadata=None):
        entry = ContextEntry(source, content, tokens=tokens, metadata=metadata)
        key = self._key(source, version)
        if key in self._entries:
            return entry
        if len(self._entries) >= self.max_entries:
            self._evict()
        self._entries[key] = entry
        self._order.append(key)
        return entry

    def _evict(self):
        if not self._order:
            return
        oldest = self._order.pop(0)
        self._entries.pop(oldest, None)

    @_synchronized
    def invalidate(self, source=None):
        if source is None:
            self._entries.clear()
            self._order.clear()
            return
        prefix = f"{source}::"
        for key in list(self._entries):
            if key.startswith(prefix):
                self._entries.pop(key, None)
                try:
                    self._order.remove(key)
                except ValueError:
                    pass

    @_synchronized
    def stats(self):
        return {"entries": len(self._entries), "max_entries": self.max_entries}


def deduplicate(entries):
    """Remove duplicate context entries by content hash, keeping the first."""
    seen = set()
    unique = []
    for entry in entries:
        if entry.content_hash in seen:
            continue
        seen.add(entry.content_hash)
        unique.append(entry)
    return unique


def compress_entries(entries, limit):
    """Compress context entries toward a token budget.

    Keeps the most relevant (first) entries verbatim and truncates the rest,
    returning (kept_entries, dropped_count, total_tokens).
    """
    kept = []
    total = 0
    dropped = 0
    for entry in entries:
        if total + entry.tokens > limit.max_tokens and kept:
            dropped += 1
            continue
        content = entry.content
        if len(content) > limit.max_file_chars:
            content = content[:limit.max_file_chars].rsplit("\n", 1)[0] + "\n..."
            entry.content = content
            entry.tokens = estimate_tokens(content)
        if total + entry.tokens > limit.max_tokens and kept:
            dropped += 1
            continue
        kept.append(entry)
        total += entry.tokens
        if len(kept) >= limit.max_files:
            dropped += len(entries) - len(kept) - dropped
            break
    return kept, dropped, total


class ContextBuilder:
    """Builds a bounded, relevant, deduplicated context block for one task."""

    def __init__(self, limit=None, cache=None):
        self.limit = limit or ContextLimit()
        self.cache = cache or ContextCache()

    def from_repository(self, full_name, question, ref=None):
        """Retrieve relevant files from a repository as context entries.

        Fetches file contents from GitHub on demand, capped by limits.
        """
        retriever = CodeRetriever(full_name)
        relevant = retriever.search(question, limit=self.limit.max_files * 2)
        entries = []
        fetched = 0
        for result in relevant:
            if fetched >= self.limit.max_files:
                break
            path = result["path"]
            if is_secret_like(path):
                # Defense in depth: never fetch or send credential files even
                # if an older index still lists them.
                continue
            source = f"github:{full_name}#{path}"
            version = result.get("sha") or ""
            content = self.cache.get(source, version)
            if content is None:
                fetched_data = retriever.fetch_content(path, ref=ref)
                fetched += 1
                if not fetched_data:
                    continue
                content = fetched_data.get("text", "")
                self.cache.put(source, version, content,
                               metadata={"sha": result.get("sha"),
                                         "size": result.get("size")})
            entry = ContextEntry(
                source=source,
                content=content,
                metadata={"repository": full_name, "path": path,
                          "score": result.get("score", 0)},
            )
            entries.append(entry)
        entries = deduplicate(entries)
        return entries

    def build(self, entries, question=None):
        """Compress and finalize context entries into a text block."""
        entries = deduplicate(entries)
        kept, dropped, total = compress_entries(entries, self.limit)
        blocks = []
        for entry in kept:
            blocks.append(
                f"### Source: {entry.source}\n{entry.content}\n")
        text = "\n".join(blocks)
        if dropped:
            text += f"\n... ({dropped} more relevant files omitted for brevity)"
        return {
            "text": text,
            "tokens": total,
            "files_included": len(kept),
            "files_omitted": dropped,
            "limit": repr(self.limit),
        }


# Module-level default cache shared across builders (process lifetime).
DEFAULT_CACHE = ContextCache()
