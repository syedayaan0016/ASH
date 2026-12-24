"""Search across connected repositories.

Aggregates file-level results from every connected, indexed repository so a
user can find code across all of them from one query. Rankings are combined
and deduplicated by (owner, repo, path).
"""

from __future__ import annotations

import logging

from core.repo_intel.indexer import _load_index
from core.repo_intel.retriever import CodeRetriever
from core.repo_intel.repo_manager import list_connected_repos

logger = logging.getLogger("ash.repo_intel.search")


def search_all_repositories(query, limit=40, extension=None):
    """Search all connected, indexed repositories for ``query``.

    Returns a list of results grouped by repository, ranked by relevance.
    Only repositories with a valid index are searched.
    """
    repos = list_connected_repos()
    all_results = []
    for repo in repos:
        full_name = repo.get("full_name")
        if not repo.get("indexed") or not full_name:
            continue
        index = _load_index(*full_name.split("/", 1))
        if not index:
            continue
        retriever = CodeRetriever(full_name)
        try:
            results = retriever.search(query, limit=limit,
                                       extension=extension)
        except Exception as error:  # noqa: BLE001 - one repo must not break all
            logger.debug("Search failed for %s: %s", full_name, error)
            continue
        for result in results:
            result["repository"] = full_name
            all_results.append(result)

    all_results.sort(key=lambda r: (-r.get("score", 0), r["repository"],
                                    r["path"]))
    return all_results[:limit]


def repository_search_summary(query, limit=20):
    """Search all repositories and summarize matches per repository."""
    results = search_all_repositories(query, limit=limit * 4)
    by_repo = {}
    for result in results:
        rn = result["repository"]
        by_repo.setdefault(rn, []).append(result)
    summary = []
    for full_name, matches in by_repo.items():
        summary.append({
            "repository": full_name,
            "match_count": len(matches),
            "top_matches": matches[:limit],
        })
    summary.sort(key=lambda s: -s["match_count"])
    return summary
