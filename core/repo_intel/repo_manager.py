"""Repository connection management for ASH Repository Intelligence.

Tracks connected GitHub repositories, their indexing state, and permission
status. All state lives server-side:

* ``automation/state/repos.json`` — connected repo metadata (no tokens).
* ``config/github_tokens.json`` — per-repo GitHub tokens (0o600, server-side).

Tokens never reach the frontend; the frontend only sees repo names, indexing
status and file counts. Disconnecting a repository removes its token and its
indexed data.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from core.repo_intel.github_client import (
    GitHubClient, GitHubError, load_github_token, remove_github_token,
    store_github_token,
)

logger = logging.getLogger("ash.repo_intel.repo_manager")

# This file is two levels below the repo root (core/repo_intel),
# so parents[1] would be core/ and would write tokens into the tree.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
REPOS_FILE = PROJECT_ROOT / "automation" / "state" / "repos.json"
INDEX_DIR = PROJECT_ROOT / "automation" / "state" / "repos_index"


class RepoManagerError(ValueError):
    pass


_OWNER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,38}$")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")


def _normalize_repo(full_name):
    if not isinstance(full_name, str):
        raise RepoManagerError("Use owner/repo format (e.g. ash-assistant/ASH).")
    if full_name != full_name.strip() or any(
            ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in full_name):
        raise RepoManagerError(
            "Invalid GitHub owner/repository name (letters, digits, '.', '_' and '-' only).")
    parts = full_name.split("/", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise RepoManagerError("Use owner/repo format (e.g. ash-assistant/ASH).")
    owner, repo = parts
    if not _OWNER_RE.fullmatch(owner) or not _REPO_RE.fullmatch(repo) or repo in {".", ".."}:
        raise RepoManagerError(
            "Invalid GitHub owner/repository name (letters, digits, '.', '_' and '-' only).")
    return owner, repo


def _canonical_repo_name(owner, repo):
    owner, repo = _normalize_repo(f"{owner}/{repo}")
    return f"{owner}/{repo}".lower()


# Serialize repo-state mutations and index persistence. Reentrant (RLock)
# so index_repository, which holds the lock, can call set_indexing safely.
_repo_intel_lock = threading.RLock()


@contextmanager
def repo_intel_lock():
    """Hold the repo_intel lock (reentrant, in-process)."""
    with _repo_intel_lock:
        yield


def _atomic_write_json(path, data, mode=0o600):
    """Write JSON atomically with the final mode from the first byte.

    The temporary file is created with ``os.open`` and the requested mode
    (plus ``fchmod`` against the umask), so a token or private-repo record is
    never world-readable, even for the moment before a chmod.
    """
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = None
    try:
        descriptor = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        try:
            os.fchmod(descriptor, mode)
        except OSError:
            pass
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            descriptor = None
            handle.write(json.dumps(data, indent=2))
        os.replace(tmp, path)
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        try:
            tmp.unlink()
        except OSError:
            pass


def _load_repos():
    if not REPOS_FILE.exists():
        return {"repos": {}}
    try:
        data = json.loads(REPOS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("repos"), dict):
            return data
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    return {"repos": {}}


def _save_repos(data):
    _atomic_write_json(REPOS_FILE, data, mode=0o600)


def _index_dir_for(owner, repo):
    owner, repo = _normalize_repo(f"{owner}/{repo}")
    safe = f"{owner}_{repo}".replace("/", "_").lower()
    return INDEX_DIR / safe


def list_connected_repos():
    """Return metadata for every connected repository (no secrets)."""
    data = _load_repos()
    result = []
    for full_name, entry in data["repos"].items():
        if not isinstance(entry, dict):
            continue
        result.append({
            "full_name": full_name,
            "owner": entry.get("owner"),
            "name": entry.get("name"),
            "private": bool(entry.get("private")),
            "html_url": entry.get("html_url"),
            "description": entry.get("description"),
            "default_branch": entry.get("default_branch"),
            "language": entry.get("language"),
            "connected_at": entry.get("connected_at"),
            "indexed": bool(entry.get("indexed")),
            "indexed_at": entry.get("indexed_at"),
            "file_count": entry.get("file_count", 0),
            "index_status": entry.get("index_status", "idle"),
            "progress": entry.get("progress", 0),
            "token_configured": bool(entry.get("token_configured")),
            "permissions": entry.get("permissions") or {},
        })
    result.sort(key=lambda r: r.get("full_name") or "")
    return result


def get_repo(owner, repo):
    """Return metadata for one connected repository, or None."""
    try:
        canonical = _canonical_repo_name(owner, repo)
    except RepoManagerError:
        return None
    data = _load_repos()
    entry = data["repos"].get(canonical)
    if not isinstance(entry, dict):
        return None
    return dict(entry)


def connect_repository(full_name, token=None):
    """Connect to a GitHub repository and record authorization.

    Validates access by calling the GitHub API. Stores the token server-side
    only when provided. Returns the repository metadata.
    """
    owner, repo = _normalize_repo(full_name)
    canonical = _canonical_repo_name(owner, repo)
    client = GitHubClient(token=load_github_token(owner, repo) or token)
    try:
        metadata = client.get_repo(owner, repo)
    except GitHubError as error:
        logger.warning("GitHub connect failed for %s: %s", canonical, error)
        raise RepoManagerError(str(error)) from error

    permissions = metadata.get("permissions") or {}
    can_read = bool(permissions.get("pull") or permissions.get("admin"))
    if not can_read:
        raise RepoManagerError(
            f"GitHub token cannot read '{canonical}' (no pull/admin permission).")

    # Persist token server-side (0o600). Public repos work without a token.
    # (stored inside the lock below, atomically with the repo entry)
    if token:
        token_configured = True
    else:
        existing = get_repo(owner, repo)
        token_configured = bool((existing or {}).get("token_configured"))

    entry = {
        "owner": owner,
        "name": repo,
        "full_name": full_name.lower(),
        "private": bool(metadata.get("private")),
        "html_url": metadata.get("html_url"),
        "description": metadata.get("description"),
        "default_branch": metadata.get("default_branch"),
        "language": metadata.get("language"),
        "size_kb": metadata.get("size_kb"),
        "connected_at": time.time(),
        "updated_at": metadata.get("updated_at"),
        "indexed": False,
        "index_status": "idle",
        "progress": 0,
        "file_count": 0,
        "token_configured": bool(token_configured),
        "permissions": permissions,
    }
    with repo_intel_lock():
        if token:
            store_github_token(owner, repo, token)
        data = _load_repos()
        data["repos"][canonical] = entry
        _save_repos(data)
    return entry


def disconnect_repository(full_name):
    """Disconnect a repository: remove its token and all indexed data."""
    owner, repo = _normalize_repo(full_name)
    canonical = _canonical_repo_name(owner, repo)

    with repo_intel_lock():
        remove_github_token(owner, repo)
        data = _load_repos()
        removed = data["repos"].pop(canonical, None) is not None
        _save_repos(data)

        index_dir = _index_dir_for(owner, repo)
        removed_index = False
        if index_dir.is_dir():
            import shutil
            shutil.rmtree(index_dir, ignore_errors=True)
            removed_index = True

    logger.info("Disconnected repository %s (token=%s, index=%s)",
                canonical, removed, removed_index)
    return removed or removed_index


def refresh_repo_status(full_name):
    """Re-check GitHub access and metadata for a connected repository."""
    owner, repo = _normalize_repo(full_name)
    canonical = _canonical_repo_name(owner, repo)
    entry = get_repo(owner, repo)
    if entry is None:
        raise RepoManagerError(f"Repository '{canonical}' is not connected.")
    client = GitHubClient(token=load_github_token(owner, repo))
    try:
        metadata = client.get_repo(owner, repo)
    except GitHubError as error:
        raise RepoManagerError(str(error)) from error
    with repo_intel_lock():
        data = _load_repos()
        target = data["repos"].get(canonical)
        if not isinstance(target, dict):
            raise RepoManagerError(
                f"Repository '{canonical}' is not connected.")
        target.update({
            "private": bool(metadata.get("private")),
            "description": metadata.get("description"),
            "default_branch": metadata.get("default_branch"),
            "language": metadata.get("language"),
            "size_kb": metadata.get("size_kb"),
            "updated_at": metadata.get("updated_at"),
            "permissions": metadata.get("permissions") or {},
            "token_configured": bool(load_github_token(owner, repo)
                                     or target.get("token_configured")),
        })
        _save_repos(data)
    return target


def index_status(full_name):
    """Return the indexing status summary for a repository."""
    owner, repo = _normalize_repo(full_name)
    entry = get_repo(owner, repo)
    if entry is None:
        raise RepoManagerError(f"Repository '{_canonical_repo_name(owner, repo)}' is not connected.")
    return {
        "full_name": _canonical_repo_name(owner, repo),
        "indexed": bool(entry.get("indexed")),
        "index_status": entry.get("index_status", "idle"),
        "progress": entry.get("progress", 0),
        "file_count": entry.get("file_count", 0),
        "indexed_at": entry.get("indexed_at"),
    }


def set_indexing(full_name, *, status, progress=None, file_count=None,
                 indexed=None, indexed_at=None):
    """Update indexing bookkeeping for a repository."""
    owner, repo = _normalize_repo(full_name)
    canonical = _canonical_repo_name(owner, repo)
    with repo_intel_lock():
        data = _load_repos()
        target = data["repos"].get(canonical)
        if not isinstance(target, dict):
            raise RepoManagerError(
                f"Repository '{canonical}' is not connected.")
        target["index_status"] = status
        if progress is not None:
            target["progress"] = progress
        if file_count is not None:
            target["file_count"] = file_count
        if indexed is not None:
            target["indexed"] = bool(indexed)
        if indexed_at is not None:
            target["indexed_at"] = indexed_at
        _save_repos(data)
    return target


def mark_indexed(full_name, file_count=None):
    """Mark a repository as fully indexed."""
    return set_indexing(
        full_name, status="indexed", progress=100,
        file_count=file_count, indexed=True,
        indexed_at=time.time())


def github_client_for(full_name):
    """Return an authenticated GitHubClient for a connected repository."""
    owner, repo = _normalize_repo(full_name)
    entry = get_repo(owner, repo)
    if entry is None:
        raise RepoManagerError(f"Repository '{full_name}' is not connected.")
    return GitHubClient(token=load_github_token(owner, repo))
