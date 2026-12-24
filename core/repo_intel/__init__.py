"""ASH Repository Intelligence.

Connects to GitHub repositories (public, and private via explicitly
authorized tokens), indexes their structure, enables file/symbol discovery,
smart retrieval, repository summaries and cross-repository search.

All GitHub access is server-side; tokens are stored in config/github_tokens.json
(mode 0o600) and never reach the frontend.
"""

from core.repo_intel.github_client import (
    GitHubClient, GitHubError, load_github_token, remove_github_token,
    store_github_token,
)
from core.repo_intel.indexer import (
    index_repository, incremental_update, list_indexed_files,
    remove_repository_index,
)
from core.repo_intel.repo_manager import (
    RepoManagerError, connect_repository, disconnect_repository,
    get_repo, github_client_for, index_status, list_connected_repos,
    mark_indexed, refresh_repo_status, set_indexing,
)
from core.repo_intel.search import repository_search_summary, search_all_repositories
from core.repo_intel.summarizer import architecture_map, build_summary, cache_summary
from core.repo_intel.symbols import discover_symbols, search_symbols

__all__ = [
    "GitHubClient", "GitHubError", "RepoManagerError",
    "connect_repository", "disconnect_repository", "get_repo",
    "github_client_for", "index_status", "list_connected_repos",
    "load_github_token", "mark_indexed", "refresh_repo_status",
    "remove_github_token", "set_indexing", "store_github_token",
    "index_repository", "incremental_update", "list_indexed_files",
    "remove_repository_index",
    "search_all_repositories", "repository_search_summary",
    "build_summary", "architecture_map", "cache_summary",
    "discover_symbols", "search_symbols",
]
