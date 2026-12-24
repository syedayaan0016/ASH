"""Hermetic tests for the read-only shared agent/skill/MCP catalog.

No network, no credentials, no configuration changes: the catalog is a
static reference file validated in memory only.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp_hub.catalog import (
    VALID_ADOPTION,
    VALID_CLIENTS,
    CatalogEntry,
    CatalogError,
    load_catalog,
)


@pytest.fixture
def catalog():
    return load_catalog()


def test_catalog_loads(catalog):
    assert catalog.version == 1
    assert catalog.researched_at == "2026-12-20"
    assert catalog.servers and catalog.agents and catalog.skills
    assert "context7" in catalog.servers
    assert "serena" in catalog.servers
    assert "github-mcp-server" in catalog.servers
    assert "playwright-mcp" in catalog.servers
    assert "ceo" in catalog.agents
    assert "security-audit" in catalog.skills
    assert "context7-mcp" in catalog.skills
    assert catalog.guards


def test_entry_shapes_are_public_and_secret_free(catalog):
    summary = catalog.summary()
    assert summary["server_count"] == len(catalog.servers)
    assert summary["agent_count"] == len(catalog.agents)
    assert summary["skill_count"] == len(catalog.skills)
    for kind_entries in (summary["servers"], summary["agents"], summary["skills"]):
        for entry in kind_entries.values():
            assert set(entry) <= {
                "id", "source", "description", "licence", "adoption",
                "compatibility", "android_termux", "adoption_reason",
            }
            text = str(entry)
            # Descriptions legitimately mention "API key" / "token" as
            # documentation words; what must never appear are actual
            # credential values or env-var references.
            assert not any(pattern in text for pattern in (
                "sk-", "ghp_", "gho_", "github_pat_", "xoxb-", "AIza",
                "${", "bearer=", "authorization=", "api_key=",
            ))


def test_validation_rejects_bad_adoption():
    bad = {
        "id": "x", "source": "s", "description": "d", "licence": "MIT",
        "compatibility": {"antigem": "yes"}, "adoption": "maybe",
        "adoption_reason": "r",
    }
    with pytest.raises(CatalogError):
        CatalogEntry(**bad)


def test_validation_rejects_unknown_client_key():
    bad = {
        "id": "x", "source": "s", "description": "d", "licence": "MIT",
        "compatibility": {"not-a-client": "yes"}, "adoption": "reference",
        "adoption_reason": "r",
    }
    with pytest.raises(CatalogError):
        CatalogEntry(**bad)


def test_lookups_return_none_for_missing(catalog):
    assert catalog.server("does-not-exist") is None
    assert catalog.agent("does-not-exist") is None
    assert catalog.skill("does-not-exist") is None


def test_server_lookup_fields(catalog):
    ctx = catalog.server("context7")
    assert ctx is not None
    assert ctx.licence == "MIT"
    assert ctx.adoption == "adopt"
    assert ctx.compatibility["opencode"] == "native - plugins/opencode exists; opencode-prerequisites wires it as the default docs server"
    assert "https://mcp.context7.com/mcp" in ctx.raw.get("entry", "")

    serena = catalog.server("serena")
    assert serena is not None
    assert serena.licence.startswith("GPL-3.0-or-later")
    assert serena.adoption == "do-not-adopt"
    assert serena.compatibility["codex"] == "yes - --context codex"
    assert serena.compatibility["claude_code"] == "yes - --context claude-code"

    gh = catalog.server("github-mcp-server")
    assert gh is not None
    assert gh.adoption == "gate"

    pw = catalog.server("playwright-mcp")
    assert pw is not None
    assert pw.adoption == "do-not-adopt"


def test_servers_for_client(catalog):
    for client in VALID_CLIENTS:
        result = catalog.servers_for_client(client)
        assert isinstance(result, list)
        assert result == sorted(result)
    # Every researched server lists at least antigem compatibility.
    for server_id in catalog.servers:
        entry = catalog.server(server_id)
        assert entry.compatibility.get("antigem")
    with pytest.raises(CatalogError):
        catalog.servers_for_client("not-a-client")


def test_by_adoption_groups_all_entries(catalog):
    total = len(catalog.servers) + len(catalog.agents) + len(catalog.skills)
    grouped = 0
    for adoption in VALID_ADOPTION:
        groups = catalog.by_adoption(adoption)
        assert set(groups) == {"servers", "agents", "skills"}
        for kind in ("servers", "agents", "skills"):
            assert groups[kind] == sorted(groups[kind])
            grouped += len(groups[kind])
    assert grouped == total


def test_summary_adoption_keys(catalog):
    summary = catalog.summary()
    assert set(summary["adoption"]) == VALID_ADOPTION


def test_load_catalog_rejects_bad_file(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(CatalogError):
        load_catalog(bad)

    not_obj = tmp_path / "notobj.json"
    not_obj.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    with pytest.raises(CatalogError):
        load_catalog(not_obj)

    bad_section = tmp_path / "badsection.json"
    bad_section.write_text(json.dumps({"servers": "not-a-list-or-dict"}), encoding="utf-8")
    with pytest.raises(CatalogError):
        load_catalog(bad_section)
    # An empty list is a valid (empty) section.
    empty_section = tmp_path / "emptysection.json"
    empty_section.write_text(json.dumps({"servers": []}), encoding="utf-8")
    empty_catalog = load_catalog(empty_section)
    assert empty_catalog.servers == {}


def test_catalog_is_read_only(catalog):
    # Mutating the returned summary or entries must not affect the catalog.
    summary = catalog.summary()
    summary["servers"]["context7"]["adoption"] = "tampered"
    assert catalog.server("context7").adoption == "adopt"
    entry = catalog.server("context7")
    entry_raw = dict(entry.raw)
    entry_raw["tampered"] = True
    assert "tampered" not in catalog.server("context7").raw
    assert catalog.server("context7").adoption == "adopt"


def test_existing_ash_integrations_recorded(catalog):
    inv = catalog.existing_ash_integrations
    assert inv["Browser Automation"].startswith("browser_mcp")
    assert inv["REA"].startswith("rea")
    assert inv["GitHub (subset)"].startswith("jarvis_mcp")
