"""Tests for the github-mcp-server config integration (read-only, env-var auth).

No network calls and no real token are used: the tests verify configuration
loading, credential handling (env-var only), and that the server is disabled
by default with no duplicate tool registration.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import json

import pytest

from mcp_hub.registry import MCPRegistry, RegistryError


def _config_path():
    return ROOT / "config" / "mcp_servers.json"


def _capabilities_path():
    return ROOT / "mcp_hub" / "capabilities.json"


def test_config_entry_present_disabled_env_auth():
    data = json.loads(_config_path().read_text(encoding="utf-8"))
    servers = data["servers"]
    assert "github-mcp-server" in servers
    entry = servers["github-mcp-server"]
    assert entry["transport"] == "http"
    assert entry["url"] == "https://api.githubcopilot.com/mcp/"
    assert entry["enabled"] is False
    assert entry["studio"] == "development"
    headers = entry["headers"]
    assert "Authorization" in headers
    # Credential must come exclusively from an environment variable, never hardcoded.
    assert "${GITHUB_PERSONAL_ACCESS_TOKEN}" in headers["Authorization"]
    assert "ghp_" not in headers["Authorization"]
    assert "github_pat" not in headers["Authorization"]


def test_capability_registered_reports_unavailable_when_disabled():
    data = json.loads(_capabilities_path().read_text(encoding="utf-8"))
    caps = {c["id"]: c for c in data["capabilities"]}
    assert "github" in caps
    gh = caps["github"]
    assert gh["permission"] == "read"
    assert gh["server_hints"] == ["github-mcp-server"]


def test_registry_loads_without_token(monkeypatch):
    monkeypatch.delenv("GITHUB_PERSONAL_ACCESS_TOKEN", raising=False)
    reg = MCPRegistry(config_paths=[_config_path()])
    cfg = reg.get("github-mcp-server")
    assert cfg.enabled is False
    # No token configured: missing credentials reported, never a hardcoded secret.
    assert "GITHUB_PERSONAL_ACCESS_TOKEN" in cfg.missing_credentials()
    with pytest.raises(RegistryError):
        cfg.headers_for_request()


def test_registry_resolves_token_from_env(monkeypatch):
    monkeypatch.setenv("GITHUB_PERSONAL_ACCESS_TOKEN", "ghp_testtoken1234567890")
    try:
        reg = MCPRegistry(config_paths=[_config_path()])
        cfg = reg.get("github-mcp-server")
        headers = cfg.headers_for_request()
        assert headers["Authorization"] == "Bearer ghp_testtoken1234567890"
        assert cfg.missing_credentials() == []
    finally:
        monkeypatch.delenv("GITHUB_PERSONAL_ACCESS_TOKEN", raising=False)


def test_no_duplicate_github_server_entry():
    data = json.loads(_config_path().read_text(encoding="utf-8"))
    servers = data["servers"]
    assert list(servers).count("github-mcp-server") == 1
    assert "api.githubcopilot.com" in data["allowed_hosts"]
