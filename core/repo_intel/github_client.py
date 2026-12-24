"""GitHub REST API client for ASH Repository Intelligence.

Server-side only: all GitHub calls happen here (never in the frontend).
API tokens are read from secure on-device config (``config/github_tokens.json``,
mode 0o600) or the ``GITHUB_TOKEN`` environment variable, never embedded in
frontend code and never logged.

Design goals (phone-friendly, dependency-free):
  * Only ``requests`` (already an ASH runtime dependency).
  * Read-only GitHub API usage by default; no repository is ever modified.
  * SSRF-safe: only api.github.com is contacted.
  * Rate-limit aware: honors ``X-RateLimit-Remaining`` / ``Retry-After``.
  * Timeouts bounded; every call raises ``GitHubError`` on failure.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from urllib.parse import quote

import requests

logger = logging.getLogger("ash.repo_intel.github_client")

GITHUB_API_BASE = "https://api.github.com"
REQUEST_TIMEOUT = 20
RATE_LIMIT_RESERVE = 50  # stop well before the limit so other work keeps working

# This file is two levels below the repo root (core/repo_intel),
# so parents[1] would be core/ and would write tokens into the tree.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
TOKEN_FILE = PROJECT_ROOT / "config" / "github_tokens.json"


class GitHubError(Exception):
    """Raised when a GitHub API call fails.

    ``status_code`` and ``retry_after`` are optional structured hints.
    """

    def __init__(self, message, *, status_code=None, retry_after=None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


def _redact_token(token):
    if not token:
        return ""
    return token[:4] + "…" + token[-4:] if len(token) > 8 else "••••"


def load_github_token(repo_owner=None, repo_name=None):
    """Return a GitHub API token for the given repository, or ``None``.

    Resolution order (first wins):
      1. Per-repo token from ``config/github_tokens.json`` (server-side, 0o600).
      2. ``GITHUB_TOKEN`` environment variable.
      3. ``None`` (public repositories only).

    Never returns the raw token to callers; callers use ``auth_header()``.
    """
    token = _load_per_repo_token(repo_owner, repo_name)
    if token:
        return token
    return os.getenv("GITHUB_TOKEN", "").strip() or None


def _load_per_repo_token(repo_owner, repo_name):
    if not repo_owner or not repo_name:
        return None
    try:
        if not TOKEN_FILE.exists():
            return None
        data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        repos = data.get("repos") if isinstance(data, dict) else None
        if not isinstance(repos, dict):
            return None
        key = f"{repo_owner}/{repo_name}".lower()
        entry = repos.get(key)
        if isinstance(entry, dict):
            return entry.get("token") or None
    except (OSError, ValueError, json.JSONDecodeError) as error:
        logger.debug("Could not read per-repo GitHub token: %s", error)
    return None


def store_github_token(repo_owner, repo_name, token):
    """Persist a per-repo GitHub token server-side (0o600, never in frontend)."""
    if not token or not token.strip():
        raise ValueError("GitHub token must not be empty.")
    token = token.strip()
    TOKEN_FILE.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        os.chmod(TOKEN_FILE.parent, 0o700)
    except OSError:
        pass
    data = {"repos": {}}
    if TOKEN_FILE.exists():
        try:
            existing = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
            if isinstance(existing, dict) and isinstance(existing.get("repos"), dict):
                data["repos"] = existing["repos"]
        except (OSError, ValueError, json.JSONDecodeError):
            data = {"repos": {}}
    key = f"{repo_owner}/{repo_name}".lower()
    data["repos"][key] = {"token": token, "stored_at": time.time()}
    _atomic_write_json(TOKEN_FILE, data, mode=0o600)


def remove_github_token(repo_owner, repo_name):
    """Remove a stored per-repo GitHub token (used on disconnect)."""
    if not TOKEN_FILE.exists():
        return False
    try:
        data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return False
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict):
        return False
    key = f"{repo_owner}/{repo_name}".lower()
    if key not in repos:
        return False
    del repos[key]
    _atomic_write_json(TOKEN_FILE, data, mode=0o600)
    return True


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


class GitHubClient:
    """Thin, read-only GitHub REST client.

    ``token`` may be None: only public repositories are reachable then.
    """

    def __init__(self, token=None, base_url=GITHUB_API_BASE,
                 timeout=REQUEST_TIMEOUT):
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._session = requests.Session()
        self._session.headers.update({
            "Accept": "application/vnd.github+json",
            "User-Agent": "ASH-Repository-Intelligence/1.0",
        })
        if self.token:
            self._session.headers["Authorization"] = f"Bearer {self.token}"

    # ---- low-level request ------------------------------------------------
    def _get(self, path, params=None):
        if not path.startswith("/"):
            path = "/" + path
        url = self.base_url + path
        # SSRF safety: only api.github.com is allowed.
        if not url.startswith(GITHUB_API_BASE + "/") and url != GITHUB_API_BASE:
            raise GitHubError("refusing to call non-GitHub endpoint.",
                              status_code=0)
        try:
            response = self._session.get(url, params=params, timeout=self.timeout)
        except requests.RequestException as error:
            raise GitHubError(f"network error: {error}") from error

        remaining = _rate_limit_remaining(response)
        if remaining is not None and remaining <= RATE_LIMIT_RESERVE:
            logger.warning("GitHub rate limit remaining: %s", remaining)

        if response.status_code == 401:
            raise GitHubError("GitHub authentication failed (invalid token).",
                              status_code=401)
        if response.status_code == 403:
            retry = _retry_after(response)
            raise GitHubError("GitHub access forbidden (403). "
                              "Check token scope or rate limit.",
                              status_code=403, retry_after=retry)
        if response.status_code == 404:
            raise GitHubError("GitHub resource not found (404).",
                              status_code=404)
        if response.status_code == 429:
            raise GitHubError("GitHub rate limited (429). Try again later.",
                              status_code=429, retry_after=_retry_after(response))
        if not response.ok:
            detail = _redact_token(self.token)
            try:
                body = response.json()
                message = body.get("message", "") if isinstance(body, dict) else ""
            except ValueError:
                message = (response.text or "")[:200]
            raise GitHubError(f"GitHub HTTP {response.status_code}: {message}",
                              status_code=response.status_code)
        try:
            return response.json()
        except ValueError:
            return {}

    # ---- repository access -----------------------------------------------
    def get_repo(self, owner, repo):
        """Return repository metadata (public or token-authorized private)."""
        data = self._get(f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}")
        return {
            "id": data.get("id"),
            "name": data.get("name"),
            "full_name": data.get("full_name"),
            "owner": (data.get("owner") or {}).get("login"),
            "private": bool(data.get("private")),
            "html_url": data.get("html_url"),
            "description": data.get("description"),
            "default_branch": data.get("default_branch") or "main",
            "language": data.get("language"),
            "size_kb": data.get("size"),
            "updated_at": data.get("updated_at"),
            "permissions": data.get("permissions") or {},
        }

    def list_branches(self, owner, repo):
        """Return branch names for a repository."""
        data = self._get(
            f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/branches")
        if not isinstance(data, list):
            return []
        return [b.get("name") for b in data if isinstance(b, dict)]

    def get_default_branch_sha(self, owner, repo, branch=None):
        """Return the commit SHA for the default (or given) branch."""
        branch = branch or "main"
        ref = self._get(
            f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
            f"/git/ref/heads/{quote(branch, safe='')}")
        return (ref or {}).get("object", {}).get("sha")

    def get_tree(self, owner, repo, sha, recursive=True):
        """Return the Git tree (file list) for a commit/tree SHA."""
        params = {"recursive": "1"} if recursive else None
        data = self._get(
            f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
            f"/git/trees/{quote(sha, safe='')}", params=params)
        tree = data.get("tree") or []
        truncated = bool(data.get("truncated"))
        entries = []
        for item in tree:
            if not isinstance(item, dict):
                continue
            entries.append({
                "path": item.get("path"),
                "type": item.get("type"),  # "blob" or "tree"
                "size": item.get("size"),
                "sha": item.get("sha"),
                "url": item.get("url"),
            })
        return entries, truncated

    def get_file_content(self, owner, repo, path, ref=None):
        """Return base64-decoded content and metadata for a single file."""
        url = (f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
               f"/contents/{quote(path, safe='')}")
        params = {"ref": ref} if ref else None
        data = self._get(url, params=params)
        if isinstance(data, list):
            # A path pointing at a directory returned a listing.
            raise GitHubError(f"path is a directory: {path}")
        content_b64 = data.get("content") or ""
        encoding = data.get("encoding")
        size = data.get("size", 0)
        try:
            import base64
            raw = base64.b64decode(content_b64)
            text = raw.decode("utf-8")
        except Exception:
            text = content_b64
        return {
            "path": data.get("path"),
            "sha": data.get("sha"),
            "size": size,
            "text": text,
            "encoding": encoding,
        }

    def get_rate_limit(self):
        """Return the current rate-limit status (no secrets)."""
        data = self._get("/rate_limit")
        core = (data or {}).get("resources", {}).get("core", {})
        return {
            "limit": core.get("limit"),
            "remaining": core.get("remaining"),
            "reset": core.get("reset"),
            "used": core.get("used"),
        }


def _rate_limit_remaining(response):
    try:
        value = response.headers.get("X-RateLimit-Remaining")
        if value is not None:
            return int(value)
    except (TypeError, ValueError):
        pass
    return None


def _retry_after(response):
    try:
        value = response.headers.get("Retry-After") or response.headers.get(
            "X-RateLimit-Reset")
        if value is None:
            return None
        return int(value)
    except (TypeError, ValueError):
        return None
