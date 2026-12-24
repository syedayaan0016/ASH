"""Smart retrieval of relevant code from indexed repositories.

Given a query (free text, file path, or symbol name), returns the most
relevant indexed files with lightweight keyword scoring. Contents are fetched
from GitHub on demand and cached per repository.
"""

from __future__ import annotations

import logging
import re

from core.repo_intel.github_client import GitHubError
from core.repo_intel.indexer import _load_index

logger = logging.getLogger("ash.repo_intel.retriever")

_STOP = {
    "the", "a", "an", "is", "are", "was", "were", "i", "you", "we", "they",
    "it", "this", "that", "to", "of", "in", "on", "for", "and", "or", "but",
    "with", "what", "when", "where", "why", "how", "should", "could", "would",
    "can", "do", "does", "did", "my", "your", "our", "me", "us", "tell",
    "about", "please", "explain", "code", "file", "function", "class",
}


def _keywords(text):
    return {w for w in re.findall(r"[a-z0-9_]{2,}", (text or "").lower())
            if w not in _STOP}


class CodeRetriever:
    """Retrieve relevant files from one indexed repository."""

    def __init__(self, full_name):
        self.full_name = full_name.lower()
        self.owner, self.repo = self.full_name.split("/", 1)

    def _files(self):
        index = _load_index(self.owner, self.repo)
        if not index:
            return {}
        return index.get("files") or {}

    def search(self, query, limit=20, extension=None):
        """Return relevant file entries for ``query``.

        Scoring: path keyword match > extension match > size recency hint.
        Files are returned ranked by relevance; content is NOT included.
        """
        files = self._files()
        q_keywords = _keywords(query)
        # A bare path lookup takes priority.
        results = []
        for path, entry in files.items():
            if not isinstance(entry, dict):
                continue
            if extension and entry.get("extension") != extension:
                continue
            score = 0
            path_l = path.lower()
            if query.strip().lower() in path_l:
                score += 10
            path_kw = _keywords(path)
            overlap = len(q_keywords & path_kw)
            if overlap:
                score += overlap * 2
            if entry.get("indexable"):
                score += 1
            if score:
                results.append({
                    "path": path,
                    "sha": entry.get("sha"),
                    "size": entry.get("size"),
                    "extension": entry.get("extension"),
                    "indexable": entry.get("indexable", False),
                    "score": score,
                })
        results.sort(key=lambda r: (-r["score"], r["path"]))
        return results[:limit]

    def fetch_content(self, path, ref=None):
        """Fetch and return file content from GitHub (cached in-memory only)."""
        from core.repo_intel.repo_manager import get_repo
        entry = get_repo(self.owner, self.repo)
        if entry is None:
            raise ValueError(
                f"Repository '{self.full_name}' is not connected.")
        from core.repo_intel.github_client import GitHubClient
        client = GitHubClient()
        token = None
        try:
            from core.repo_intel.github_client import load_github_token
            token = load_github_token(self.owner, self.repo)
        except Exception:  # noqa: BLE001
            token = None
        client = GitHubClient(token=token)
        ref = ref or entry.get("default_branch")
        try:
            return client.get_file_content(self.owner, self.repo, path,
                                           ref=ref)
        except GitHubError as error:
            logger.debug("Fetch failed for %s: %s", path, error)
            return None

    def relevant_files(self, question, limit=10):
        """Convenience: ranked relevant files for a natural-language question."""
        return self.search(question, limit=limit)
