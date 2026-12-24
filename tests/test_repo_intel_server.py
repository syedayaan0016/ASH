"""Integration tests for the new Repository Intelligence and Token Optimizer
API endpoints in ash_ui.server. Starts a real loopback server on a free port.
"""

import http.client
import json
import sys
import threading
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ash_ui import server  # noqa: E402


def _start_server(tmp_path, monkeypatch):
    """Create a server on a free port and return (server, port, session_token)."""
    import ash_ui.server as srv
    httpd = srv.create_server("127.0.0.1", 0)
    port = httpd.server_port
    token = httpd.ash_session_token
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, port, token


def _get(port, token, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path, headers={"X-ASH-Token": token})
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read().decode() or "{}")
    finally:
        conn.close()


def _post(port, token, path, payload):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        body = json.dumps(payload).encode()
        conn.request("POST", path, body=body,
                     headers={"X-ASH-Token": token,
                              "Content-Type": "application/json"})
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read().decode() or "{}")
    finally:
        conn.close()


class FakeGitHubClient:
    def get_repo(self, owner, repo):
        return {
            "id": 1, "name": "Hello-World", "full_name": "octocat/Hello-World",
            "owner": {"login": "octocat"}, "private": False,
            "html_url": "https://github.com/octocat/Hello-World",
            "description": "a repo", "default_branch": "main",
            "language": "Python", "size": 123, "updated_at": "2026-01-01",
            "permissions": {"pull": True, "push": False, "admin": False},
        }


def test_repos_api_endpoints(tmp_path, monkeypatch):
    import core.repo_intel.repo_manager as rm
    import core.repo_intel.indexer as idx
    import core.repo_intel.github_client as gc
    import providers.quota as qmod
    # Isolate state files.
    state = tmp_path / "automation" / "state"
    state.mkdir(parents=True)
    rm.REPOS_FILE = state / "repos.json"
    rm.INDEX_DIR = state / "repos_index"
    idx.INDEX_DIR = state / "repos_index"
    gc.TOKEN_FILE = tmp_path / "config" / "github_tokens.json"
    gc.TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ASH_QUOTA_FILE", str(state / "provider_quota.json"))

    httpd, port, token = _start_server(tmp_path, monkeypatch)
    try:
        # List (empty)
        status, body = _get(port, token, "/api/repos")
        assert status == 200
        assert body["repos"] == []

        # Connect (mocked GitHub)
        with patch.object(rm, "GitHubClient", return_value=FakeGitHubClient()):
            status, body = _post(port, token, "/api/repos/connect",
                                 {"full_name": "octocat/Hello-World"})
        assert status == 200, body
        assert body["repo"]["full_name"] == "octocat/hello-world"
        # No raw GitHub token is echoed to the frontend.
        flat = json.dumps(body)
        assert "ghp_" not in flat and "github_pat_" not in flat

        # List now has one repo
        status, body = _get(port, token, "/api/repos")
        assert status == 200
        assert len(body["repos"]) == 1
        assert body["repos"][0]["full_name"] == "octocat/hello-world"

        # Status
        status, body = _get(port, token, "/api/repos/status?repo=octocat/Hello-World")
        assert status == 200
        assert body["status"]["indexed"] is False

        # Refresh
        with patch.object(rm, "GitHubClient", return_value=FakeGitHubClient()):
            status, body = _post(port, token, "/api/repos/refresh",
                                 {"full_name": "octocat/Hello-World"})
        assert status == 200, body

        # Disconnect
        status, body = _post(port, token, "/api/repos/disconnect",
                             {"full_name": "octocat/Hello-World"})
        assert status == 200, body
        assert body["disconnected"] is True

        status, body = _get(port, token, "/api/repos")
        assert status == 200
        assert body["repos"] == []
    finally:
        httpd.shutdown()


def test_token_optimizer_api_endpoints(tmp_path, monkeypatch):
    import providers.quota as qmod
    state = tmp_path / "automation" / "state"
    state.mkdir(parents=True)
    monkeypatch.setenv("ASH_QUOTA_FILE", str(state / "provider_quota.json"))

    httpd, port, token = _start_server(tmp_path, monkeypatch)
    try:
        # Usage report
        status, body = _get(port, token, "/api/token-optimizer/usage")
        assert status == 200
        assert "providers" in body
        assert "totals" in body

        # Provider status
        status, body = _get(port, token, "/api/token-optimizer/providers")
        assert status == 200
        assert "providers" in body

        # Cache stats and clear operate on the shared cache instance.
        from core.token_optimizer.cache import DEFAULT_CACHE
        DEFAULT_CACHE.put("cached-value", "unit-test-source")
        status, body = _get(port, token, "/api/token-optimizer/cache")
        assert status == 200
        assert body["cache"]["entries"] >= 1

        # Benchmarks list
        status, body = _get(port, token, "/api/token-optimizer/benchmarks")
        assert status == 200
        assert "benchmarks" in body

        # Record a benchmark
        status, body = _post(port, token, "/api/token-optimizer/benchmark",
                             {"name": "before", "tokens": 1000,
                              "requests": 10, "cost_usd": 0.10})
        assert status == 200, body
        assert body["name"] == "before"

        # Clear cache really empties the shared cache.
        status, body = _post(port, token, "/api/token-optimizer/cache/clear", {})
        assert status == 200, body
        status, body = _get(port, token, "/api/token-optimizer/cache")
        assert body["cache"]["entries"] == 0
    finally:
        httpd.shutdown()


def test_repos_status_invalid_repo_returns_json_error(tmp_path, monkeypatch):
    """Malformed/unknown repo params must yield JSON 400, not a dropped
    connection (RepoManagerError is a ValueError, so handlers catch it)."""
    import core.repo_intel.repo_manager as rm
    import core.repo_intel.indexer as idx
    import core.repo_intel.github_client as gc
    state = tmp_path / "automation" / "state"
    state.mkdir(parents=True)
    rm.REPOS_FILE = state / "repos.json"
    rm.INDEX_DIR = state / "repos_index"
    idx.INDEX_DIR = state / "repos_index"
    gc.TOKEN_FILE = tmp_path / "config" / "github_tokens.json"
    gc.TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)

    httpd, port, token = _start_server(tmp_path, monkeypatch)
    try:
        status, body = _get(port, token, "/api/repos/status?repo=ghost/ghost")
        assert status == 400, body
        assert "error" in body, body

        status, body = _get(port, token, "/api/repos/status?repo=foo")
        assert status == 400, body
        assert "error" in body, body

        status, body = _post(port, token, "/api/repos/refresh",
                             {"full_name": "ghost/ghost"})
        assert status == 400, body
        assert "error" in body, body
    finally:
        httpd.shutdown()
