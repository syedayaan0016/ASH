"""Repository summaries and architecture maps.

Builds a lightweight, text-only summary of an indexed repository: language
breakdown, directory structure, top files, and detected symbols. No model
call is required; the summary is deterministic and stored with the index so
the UI can show it without re-fetching from GitHub.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections import Counter
from pathlib import Path

from core.repo_intel.indexer import _index_dir_for, _load_index
from core.repo_intel.repo_manager import get_repo

logger = logging.getLogger("ash.repo_intel.summarizer")

_TOP_DIRS = 12
_TOP_FILES = 15


def _top_dirs(files):
    counts = Counter()
    for path in files:
        parts = Path(path).parts
        if len(parts) > 1:
            counts[parts[0]] += 1
    return counts.most_common(_TOP_DIRS)


def _language_breakdown(files):
    counts = Counter()
    for path, entry in files.items():
        if not isinstance(entry, dict):
            continue
        ext = entry.get("extension") or Path(path).suffix.lower()
        counts[ext or "(no extension)"] += 1
    return counts.most_common()


def build_summary(full_name):
    """Return a deterministic repository summary (language, dirs, top files)."""
    owner, repo = full_name.lower().split("/", 1)
    index = _load_index(owner, repo)
    if not index:
        return None
    files = index.get("files") or {}
    entry = get_repo(owner, repo)

    lang_counts = _language_breakdown(files)
    total = len(files)
    indexable = sum(1 for f in files.values() if f.get("indexable"))

    # Largest files (by size).
    sized = [(p, f.get("size", 0)) for p, f in files.items()
             if isinstance(f, dict) and isinstance(f.get("size"), int)]
    sized.sort(key=lambda item: -item[1])
    top_files = [
        {"path": p, "size": s, "extension": (files.get(p) or {}).get("extension")}
        for p, s in sized[:_TOP_FILES]
    ]

    summary = {
        "full_name": full_name,
        "owner": owner,
        "repo": repo,
        "default_branch": (entry or {}).get("default_branch"),
        "private": bool((entry or {}).get("private")),
        "language": (entry or {}).get("language"),
        "total_files": total,
        "indexable_files": indexable,
        "tree_sha": index.get("tree_sha"),
        "truncated": bool(index.get("truncated")),
        "indexed_at": index.get("indexed_at"),
        "top_directories": [{"name": d, "files": c}
                            for d, c in _top_dirs(files)],
        "language_breakdown": [{"extension": e, "files": c}
                               for e, c in lang_counts],
        "top_files": top_files,
    }
    return summary


def architecture_map(full_name):
    """Return a short architecture map: directories + key files per directory."""
    owner, repo = full_name.lower().split("/", 1)
    index = _load_index(owner, repo)
    if not index:
        return None
    files = index.get("files") or {}
    by_dir = {}
    for path, entry in files.items():
        if not isinstance(entry, dict) or not entry.get("indexable"):
            continue
        parts = Path(path).parts
        directory = parts[0] if len(parts) > 1 else "."
        by_dir.setdefault(directory, []).append(path)

    map_out = []
    for directory in sorted(by_dir, key=lambda d: -len(by_dir[d]))[:_TOP_DIRS]:
        paths = sorted(by_dir[directory])
        # Show up to 6 representative indexable files per directory.
        map_out.append({
            "directory": directory,
            "file_count": len(paths),
            "files": paths[:6],
        })
    return {
        "full_name": full_name,
        "directories": map_out,
        "total_directories": len(by_dir),
    }


def cache_summary(full_name):
    """Persist the summary + architecture map with the index (one write)."""
    owner, repo = full_name.lower().split("/", 1)
    index_dir = _index_dir_for(owner, repo)
    index_dir.mkdir(parents=True, exist_ok=True)
    try:
        index = json.loads((index_dir / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        index = {}
    index["summary"] = build_summary(full_name)
    index["architecture_map"] = architecture_map(full_name)
    index["summary_cached_at"] = time.time()
    tmp = None
    try:
        tmp = index_dir / f".summary.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(index, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, index_dir / "index.json")
        try:
            os.chmod(index_dir / "index.json", 0o600)
        except OSError:
            pass
    finally:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass
