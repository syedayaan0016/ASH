"""Repository structure indexing with incremental updates.

Connects to the GitHub Git Trees API, walks the repository file list, and
persists a compact index (paths, sizes, SHAs) per repository. Incremental
re-indexing compares the latest tree SHA against the stored one and only
re-records changed/added/removed files.

Lightweight: no file contents are fetched during indexing; contents are
retrieved on demand by the retriever. Index data lives in
automation/state/repos_index/<owner>_<repo>/.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path

from core.repo_intel.github_client import GitHubError
from core.repo_intel.repo_manager import (
    _index_dir_for, get_repo, github_client_for, repo_intel_lock,
    set_indexing,
)

logger = logging.getLogger("ash.repo_intel.indexer")

# File types ASH indexes for code intelligence. Everything else is still
# listed in the tree index but not parsed for symbols.
INDEXABLE_EXTENSIONS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".md", ".markdown",
    ".json", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".xml", ".sql", ".sh",
    ".bash", ".zsh", ".go", ".java", ".kt", ".kts", ".swift", ".rs", ".c",
    ".h", ".cpp", ".hpp", ".rb", ".php", ".dart", ".lua", ".r", ".m", ".mm",
    ".txt", ".log", ".gitignore", ".dockerfile",
}

# Never index (or later feed to a model) files that normally hold credentials.
_SECRET_EXTENSIONS = {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".kdbx"}
_SECRET_NAMES = {
    "credentials", "credentials.json", ".netrc", ".npmrc", ".pypirc",
    "secrets.json", "secrets.yaml", "secrets.yml", "id_rsa", "id_dsa",
    "id_ecdsa", "id_ed25519",
}


def is_secret_like(path):
    """True for files that commonly contain keys, tokens or passwords."""
    name = Path(str(path)).name.lower()
    if name == ".env" or name.startswith(".env."):
        return True
    if name in _SECRET_NAMES:
        return True
    if Path(name).suffix in _SECRET_EXTENSIONS:
        return True
    return name.startswith(("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"))

# Directories to skip when indexing (large, generated, or not source).
SKIP_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".ruff_cache", "node_modules",
    ".venv", "venv", "env", "build", "dist", "target", "out", ".next",
    ".expo", "android/app/build", "ios/Pods", ".gradle",
}

MAX_FILES_PER_REPO = 5000  # phone-friendly cap
MAX_FILE_BYTES_FOR_SYMBOLS = 256 * 1024  # skip symbol parsing of huge files


def _is_skipped(path):
    parts = Path(path).parts
    for part in parts:
        if part in SKIP_DIRS:
            return True
    return False


def _file_extension(path):
    return Path(path).suffix.lower()


def _tree_sha_key(tree_entries):
    """Stable hash of the tree snapshot for change detection (cheap)."""
    h = hashlib.sha256()
    for entry in sorted(tree_entries, key=lambda e: e.get("path", "")):
        h.update((entry.get("path") or "").encode("utf-8"))
        h.update(b"|")
        h.update(str(entry.get("sha")).encode("utf-8"))
        h.update(b"|")
        h.update(str(entry.get("size")).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def _load_index(owner, repo):
    index_file = _index_dir_for(owner, repo) / "index.json"
    if not index_file.exists():
        return None
    try:
        return json.loads(index_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def _save_index(owner, repo, index):
    index_dir = _index_dir_for(owner, repo)
    index_dir.mkdir(parents=True, exist_ok=True)
    index_file = index_dir / "index.json"
    tmp = None
    try:
        tmp = index_dir / f".index.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(index, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, index_file)
        try:
            os.chmod(index_file, 0o600)
        except OSError:
            pass
    finally:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass


def _remove_index(owner, repo):
    import shutil
    index_dir = _index_dir_for(owner, repo)
    shutil.rmtree(index_dir, ignore_errors=True)


def _index_repository(full_name, branch=None, force_full=False):
    """Index (or incrementally update) a connected repository.

    Returns a summary dict: files_indexed, files_changed, added, removed,
    unchanged, full_refresh, tree_sha, truncated.
    """
    from core.repo_intel.repo_manager import get_repo  # avoid circular import
    owner, repo = full_name.lower().split("/", 1)
    entry = get_repo(owner, repo)
    if entry is None:
        raise ValueError(f"Repository '{full_name}' is not connected.")

    set_indexing(full_name, status="indexing", progress=0)
    client = github_client_for(full_name)

    try:
        default_branch = entry.get("default_branch") or "main"
        ref_branch = branch or default_branch
        sha = client.get_default_branch_sha(owner, repo, ref_branch)
        if not sha:
            raise ValueError(f"Could not resolve branch '{ref_branch}'.")

        tree_entries, truncated = client.get_tree(owner, repo, sha,
                                                  recursive=True)
    except GitHubError as error:
        set_indexing(full_name, status="error", progress=0)
        raise

    # Cap for phone friendliness.
    if len(tree_entries) > MAX_FILES_PER_REPO:
        tree_entries = tree_entries[:MAX_FILES_PER_REPO]

    tree_sha = _tree_sha_key(tree_entries)
    previous = _load_index(owner, repo)

    files = {}
    added, removed, unchanged, changed = [], [], [], []
    previous_paths = set()
    previous_by_sha = {}

    if previous and not force_full:
        previous_files = previous.get("files") or {}
        previous_paths = set(previous_files.keys())
        for path, old_entry in previous_files.items():
            if isinstance(old_entry, dict):
                previous_by_sha[old_entry.get("sha")] = path

    current_paths = set()
    for entry in tree_entries:
        path = entry.get("path")
        if not path or entry.get("type") != "blob":
            continue
        if _is_skipped(path) or is_secret_like(path):
            continue
        current_paths.add(path)
        entry_sha = entry.get("sha")
        entry_size = entry.get("size")
        ext = _file_extension(path)

        if previous and not force_full and path in previous_files:
            old = previous_files[path]
            if (isinstance(old, dict)
                    and old.get("sha") == entry_sha
                    and old.get("size") == entry_size):
                unchanged.append(path)
                files[path] = old
                continue
            changed.append(path)
        else:
            added.append(path)

        files[path] = {
            "path": path,
            "sha": entry_sha,
            "size": entry_size,
            "extension": ext,
            "indexable": ext in INDEXABLE_EXTENSIONS,
            "indexed_at": time.time(),
        }

    removed = [p for p in previous_paths - current_paths]

    index = {
        "full_name": full_name,
        "owner": owner,
        "repo": repo,
        "branch": ref_branch,
        "tree_sha": tree_sha,
        "truncated": bool(truncated),
        "total_files": len(files),
        "indexable_files": sum(1 for f in files.values() if f["indexable"]),
        "indexed_at": time.time(),
        "full_refresh": bool(force_full),
        "files": files,
    }
    _save_index(owner, repo, index)

    file_count = len(files)
    set_indexing(
        full_name, status="indexed", progress=100, file_count=file_count,
        indexed=True, indexed_at=time.time())

    summary = {
        "full_name": full_name,
        "files_indexed": file_count,
        "files_changed": len(added) + len(removed) + len(changed),
        "added": len(added),
        "removed": len(removed),
        "changed": len(changed),
        "unchanged": len(unchanged),
        "full_refresh": bool(force_full),
        "tree_sha": tree_sha,
        "truncated": bool(truncated),
        "indexable_files": index["indexable_files"],
    }
    logger.info("Indexed %s: %s", full_name, summary)
    return summary


def index_repository(full_name, branch=None, force_full=False):
    """Index (or incrementally update) a connected repository.

    The whole operation is serialized with other repo_intel mutations via
    repo_intel_lock().
    """
    with repo_intel_lock():
        return _index_repository(full_name, branch=branch,
                                 force_full=force_full)


def incremental_update(full_name):
    """Re-index only if the tree SHA changed; returns the summary or None."""
    owner, repo = full_name.lower().split("/", 1)
    entry = get_repo(owner, repo)
    if entry is None:
        raise ValueError(f"Repository '{full_name}' is not connected.")
    client = github_client_for(full_name)
    try:
        default_branch = entry.get("default_branch") or "main"
        sha = client.get_default_branch_sha(owner, repo, default_branch)
        if not sha:
            return None
        previous = _load_index(owner, repo)
        if previous and previous.get("tree_sha") == sha:
            return None  # no change
    except GitHubError:
        return None
    return index_repository(full_name, branch=default_branch, force_full=False)


def list_indexed_files(full_name, extension=None, limit=200):
    """Return indexed file entries for a repository."""
    owner, repo = full_name.lower().split("/", 1)
    index = _load_index(owner, repo)
    if not index:
        return []
    files = index.get("files") or {}
    result = []
    for path, entry in files.items():
        if not isinstance(entry, dict):
            continue
        if extension and entry.get("extension") != extension:
            continue
        result.append({
            "path": path,
            "sha": entry.get("sha"),
            "size": entry.get("size"),
            "extension": entry.get("extension"),
            "indexable": entry.get("indexable", False),
        })
    result.sort(key=lambda f: f["path"])
    return result[:limit]


def remove_repository_index(full_name):
    """Delete the persisted index for a repository (on disconnect)."""
    owner, repo = full_name.lower().split("/", 1)
    with repo_intel_lock():
        _remove_index(owner, repo)
