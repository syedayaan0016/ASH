"""File and symbol discovery for indexed repositories.

Phone-friendly, dependency-free symbol extraction using regex patterns per
language. No tree-sitter or heavy parser is bundled (ASH never downloads
models or heavy tools). Results are cached with the repository index.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from core.repo_intel.github_client import GitHubError
from core.repo_intel.indexer import _index_dir_for, MAX_FILE_BYTES_FOR_SYMBOLS
from core.repo_intel.repo_manager import get_repo, github_client_for

logger = logging.getLogger("ash.repo_intel.symbols")

# Regex-based symbol patterns per language. Each yields (name, kind, line).
_SYMBOL_PATTERNS = {
    "python": [
        (re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)", re.M),
         "function"),
        (re.compile(r"^\s*class\s+([A-Za-z_][A-Za-z0-9_]*)", re.M),
         "class"),
    ],
    "javascript": [
        (re.compile(r"(?:function\s+([A-Za-z_][A-Za-z0-9_]*))", re.M),
         "function"),
        (re.compile(r"(?:const|let|var)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=", re.M),
         "variable"),
        (re.compile(r"class\s+([A-Za-z_][A-Za-z0-9_]*)", re.M), "class"),
    ],
    "typescript": [
        (re.compile(r"(?:function\s+([A-Za-z_][A-Za-z0-9_]*))", re.M),
         "function"),
        (re.compile(r"(?:const|let|var)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=", re.M),
         "variable"),
        (re.compile(r"(?:class|interface|enum|type)\s+([A-Za-z_][A-Za-z0-9_]*)",
                    re.M), "type"),
    ],
    "java": [
        (re.compile(r"(?:public|private|protected|static|\s)*[\w<>\[\]?,.\s]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", re.M),
         "method"),
        (re.compile(r"(?:class|interface|enum)\s+([A-Za-z_][A-Za-z0-9_]*)", re.M),
         "type"),
    ],
    "go": [
        (re.compile(r"func\s+([A-Za-z_][A-Za-z0-9_]*)", re.M), "function"),
        (re.compile(r"type\s+([A-Za-z_][A-Za-z0-9_]*)\s", re.M), "type"),
    ],
    "rust": [
        (re.compile(r"(?:pub\s+)?fn\s+([A-Za-z_][A-Za-z0-9_]*)", re.M),
         "function"),
        (re.compile(r"(?:pub\s+)?(?:struct|enum|trait|type)\s+([A-Za-z_][A-Za-z0-9_]*)",
                    re.M), "type"),
    ],
    "c": [
        (re.compile(r"[\w\s*]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", re.M),
         "function"),
    ],
    "cpp": [
        (re.compile(r"[\w\s:&*<>]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", re.M),
         "function"),
        (re.compile(r"(?:class|struct)\s+([A-Za-z_][A-Za-z0-9_]*)", re.M),
         "type"),
    ],
    "kotlin": [
        (re.compile(r"(?:public|private|internal|protected|fun\s+)(?:fun\s+)?([A-Za-z_][A-Za-z0-9_]*)", re.M),
         "function"),
        (re.compile(r"(?:class|interface|object|enum)\s+([A-Za-z_][A-Za-z0-9_]*)",
                    re.M), "type"),
    ],
    "swift": [
        (re.compile(r"(?:public|private|internal|func\s+)(?:func\s+)?([A-Za-z_][A-Za-z0-9_]*)", re.M),
         "function"),
        (re.compile(r"(?:class|struct|enum|protocol)\s+([A-Za-z_][A-Za-z0-9_]*)",
                    re.M), "type"),
    ],
    "ruby": [
        (re.compile(r"def\s+([A-Za-z_][A-Za-z0-9_!?]*)", re.M), "function"),
        (re.compile(r"class\s+([A-Za-z_][A-Za-z0-9_]*)", re.M), "type"),
    ],
    "php": [
        (re.compile(r"(?:function)\s+([A-Za-z_][A-Za-z0-9_]*)", re.M),
         "function"),
        (re.compile(r"class\s+([A-Za-z_][A-Za-z0-9_]*)", re.M), "type"),
    ],
    "dart": [
        (re.compile(r"(?:Future|Stream|void|int|String|bool|double|dynamic|var)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", re.M),
         "function"),
        (re.compile(r"(?:class|interface|enum|mixin)\s+([A-Za-z_][A-Za-z0-9_]*)",
                    re.M), "type"),
    ],
}

_EXTENSION_LANGUAGE = {
    ".py": "python", ".js": "javascript", ".ts": "typescript",
    ".tsx": "typescript", ".jsx": "javascript", ".java": "java",
    ".go": "go", ".rs": "rust", ".c": "c", ".cpp": "cpp", ".hpp": "cpp",
    ".rb": "ruby", ".php": "php", ".kt": "kotlin", ".kts": "kotlin",
    ".swift": "swift", ".dart": "dart",
}

_MAX_SYMBOLS_PER_FILE = 60


def _language_for(path):
    return _EXTENSION_LANGUAGE.get(Path(path).suffix.lower())


def _extract_symbols(text, language):
    patterns = _SYMBOL_PATTERNS.get(language)
    if not patterns:
        return []
    symbols = []
    seen = set()
    for pattern, kind in patterns:
        for match in pattern.finditer(text):
            name = match.group(1)
            if not name or name in seen:
                continue
            line = text[:match.start()].count("\n") + 1
            symbols.append({"name": name, "kind": kind, "line": line})
            seen.add(name)
            if len(symbols) >= _MAX_SYMBOLS_PER_FILE:
                return symbols
    return symbols


def discover_symbols(full_name, path):
    """Return symbols for one indexed file, fetching its content on demand."""
    owner, repo = full_name.lower().split("/", 1)
    entry = get_repo(owner, repo)
    if entry is None:
        raise ValueError(f"Repository '{full_name}' is not connected.")
    index = _load_index(owner, repo)
    files = (index or {}).get("files") or {}
    file_entry = files.get(path)
    if not file_entry:
        return []
    if not file_entry.get("indexable"):
        return []
    if (file_entry.get("size") or 0) > MAX_FILE_BYTES_FOR_SYMBOLS:
        return []
    client = github_client_for(full_name)
    try:
        content = client.get_file_content(owner, repo, path,
                                          ref=entry.get("default_branch"))
    except GitHubError as error:
        logger.debug("Could not fetch %s for symbols: %s", path, error)
        return []
    text = content.get("text", "")
    language = _language_for(path)
    if not language:
        return []
    return _extract_symbols(text, language)


def search_symbols(full_name, query, limit=25):
    """Search indexed files for files/symbols matching ``query``.

    Returns file entries with matched symbols. No content fetch unless a file
    matches by path first (keeps calls minimal).
    """
    owner, repo = full_name.lower().split("/", 1)
    index = _load_index(owner, repo)
    if not index:
        return []
    files = index.get("files") or {}
    q = query.lower()
    results = []
    for path, entry in files.items():
        if not isinstance(entry, dict):
            continue
        path_match = q in path.lower()
        if not path_match:
            continue
        result = {
            "path": path,
            "sha": entry.get("sha"),
            "size": entry.get("size"),
            "extension": entry.get("extension"),
            "indexable": entry.get("indexable", False),
            "symbols": [],
            "match": "path",
        }
        if entry.get("indexable"):
            symbols = discover_symbols(full_name, path)
            sym_matches = [s for s in symbols
                           if q in s["name"].lower()]
            if sym_matches:
                result["symbols"] = sym_matches
                result["match"] = "symbol"
        results.append(result)
        if len(results) >= limit:
            break
    return results


def _load_index(owner, repo):
    index_file = _index_dir_for(owner, repo) / "index.json"
    if not index_file.exists():
        return None
    try:
        return json.loads(index_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None
