"""Tests for the canonical agent workforce registry and platform adapters."""
import json
import sys
try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from automation import agents as legacy_agents  # noqa: E402
from automation.workforce import adapters  # noqa: E402
from automation.workforce import registry as workforce  # noqa: E402


def test_registry_loads_and_validates():
    registry = workforce.AgentRegistry.load()
    assert len(registry) >= 10
    assert len(registry.ids()) == len(set(registry.ids()))
    for spec in registry:
        assert spec.license and spec.source and spec.source_version
        assert set(spec.context_scope) <= workforce.CONTEXT_KEYS
        assert set(spec.harnesses) <= set(workforce.HARNESSES)


def test_duplicate_id_rejected():
    registry = workforce.AgentRegistry.load()
    spec = registry.get("code-reviewer")
    with pytest.raises(workforce.RegistryError, match="duplicate agent id"):
        workforce.AgentRegistry([spec, replace(spec, name="Copy")])


def test_duplicate_capability_signature_rejected():
    registry = workforce.AgentRegistry.load()
    spec = registry.get("code-reviewer")
    clone = replace(spec, id="code-reviewer-copy", name="Code Reviewer Copy")
    with pytest.raises(workforce.RegistryError, match="duplicate agent capability signature"):
        workforce.AgentRegistry([spec, clone])


def test_invalid_definition_rejected():
    with pytest.raises(workforce.RegistryError, match="invalid agent id"):
        workforce.AgentSpec.from_dict({"id": "../escape"})


def test_select_ranks_by_overlap_and_never_returns_unrelated():
    registry = workforce.AgentRegistry.load()
    picks = registry.select(["security", "threat-modeling"], limit=2)
    assert picks and picks[0].id == "security-auditor"
    assert all(p.has_capability("security") for p in picks)
    assert registry.select(["no-such-capability"]) == ()


def test_select_prefers_higher_overlap_over_insertion_order():
    # H2 (SAGE): select() must actually sort. documentation-specialist has
    # overlap 2 here; software-architect only 1 and appears earlier in
    # definitions.json, so insertion order alone would pick the wrong agent.
    registry = workforce.AgentRegistry.load()
    picks = registry.select(["documentation", "technical-writing", "architecture"], limit=1)
    assert picks[0].id == "documentation-specialist"
    # frontend-developer (css+javascript+ui-implementation) beats
    # backend-developer (python only) for a mixed query.
    picks = registry.select(["python", "css", "javascript"], limit=1)
    assert picks[0].id == "frontend-developer"
    # Full ranking is overlap-descending.
    ranked = registry.select(["python", "css", "javascript"], limit=None)
    overlaps = [len({"python", "css", "javascript"} & set(s.capabilities)) for s in ranked]
    assert overlaps == sorted(overlaps, reverse=True)


def test_harness_filter_and_provider_health():
    registry = workforce.AgentRegistry.load()
    for spec in registry.by_harness("codex"):
        assert spec.supports("codex")
    assert registry.by_harness("antigem")
    health = registry.health(lambda provider: provider == "coding")
    assert health["backend-developer"]["state"] == "available"
    assert health["security-auditor"]["state"] == "unavailable"


def test_context_scope_is_bounded_per_agent():
    registry = workforce.AgentRegistry.load()
    for spec in registry:
        prompt = adapters.agent_prompt(spec)
        for key in workforce.CONTEXT_KEYS:
            if key not in spec.context_scope:
                assert key not in prompt
        assert "Allowed context: " + ", ".join(spec.context_scope) in prompt


def test_tool_permissions_are_explicit_and_default_deny():
    registry = workforce.AgentRegistry.load()
    for spec in registry:
        permissions = adapters.tool_permissions(spec)
        assert set(permissions) == set(adapters.ALL_TOOLS)
        assert {tool for tool, allowed in permissions.items() if allowed} == set(spec.tools)
    reviewer = registry.get("code-reviewer")
    assert not reviewer.allows_tool("write") and not reviewer.allows_tool("shell")


def test_opencode_adapter_renders_native_files(tmp_path):
    registry = workforce.AgentRegistry.load()
    files = adapters.export_platform(registry, "opencode", tmp_path)
    assert all(path.is_file() for path in files)
    markdown = (tmp_path / "opencode" / "code-reviewer.md").read_text(encoding="utf-8")
    assert markdown.startswith("---\n")
    assert 'description: "Reviews diffs' in markdown
    assert "mode: subagent" in markdown
    assert "  write: false" in markdown
    fragment = json.loads((tmp_path / "opencode" / "agents.fragment.json").read_text())
    assert set(fragment["agents"]) == {spec.id for spec in registry.by_harness("opencode")}
    # Verified on opencode v2.5.1: fragment honours description/mode/system
    # only; tools/permission keys are inert there, so they must stay absent.
    reviewer = fragment["agents"]["code-reviewer"]
    assert reviewer["mode"] == "subagent"
    assert reviewer["system"].startswith("You are Code Reviewer")
    assert "tools" not in reviewer and "permission" not in reviewer


def test_codex_adapter_renders_parseable_toml(tmp_path):
    registry = workforce.AgentRegistry.load()
    files = adapters.export_platform(registry, "codex", tmp_path)
    assert files
    for path in files:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        assert data["name"] == path.stem
        assert {"description", "developer_instructions", "sandbox_mode"} <= set(data)
    assert tomllib.loads((tmp_path / "codex" / "code-reviewer.toml").read_text())["sandbox_mode"] == "read-only"
    assert tomllib.loads((tmp_path / "codex" / "backend-developer.toml").read_text())["sandbox_mode"] == "workspace-write"


def test_antigem_manifest_is_staged_and_scoped(tmp_path):
    registry = workforce.AgentRegistry.load()
    files = adapters.export_platform(registry, "antigem", tmp_path)
    manifest = json.loads(files[0].read_text())
    assert manifest["canonical"].endswith("definitions.json")
    for agent in manifest["agents"]:
        assert agent["delegation"] == {"can_delegate": False, "max_children": 0}
        assert set(agent["context_scope"]) <= workforce.CONTEXT_KEYS
        assert set(agent["tools"]) == set(adapters.ALL_TOOLS)


def test_export_all_writes_license_manifest(tmp_path):
    registry = workforce.AgentRegistry.load()
    result = adapters.export_all(registry, tmp_path)
    assert set(result) == {"opencode", "codex", "antigem", "license"}
    manifest = json.loads((tmp_path / "LICENSE_MANIFEST.json").read_text())
    assert {entry["id"] for entry in manifest["agents"]} == set(registry.ids())
    assert all(entry["license"] for entry in manifest["agents"])


def test_export_rejects_unknown_platform(tmp_path):
    registry = workforce.AgentRegistry.load()
    with pytest.raises(workforce.RegistryError, match="unknown platform"):
        adapters.export_platform(registry, "nowhere", tmp_path)


def test_existing_legacy_roles_are_preserved():
    assert set(legacy_agents.ROLES) == {"planner", "coder", "reviewer", "tester"}
    registry = workforce.AgentRegistry.load()
    mapped = {spec.legacy_role for spec in registry if spec.legacy_role}
    assert {"coder", "reviewer", "tester"} <= mapped
