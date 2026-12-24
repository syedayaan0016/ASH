"""Tests for the shared specialist registry: unification, gate roles, no drift."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from shared.agents import SharedRegistry, SharedRegistryError


@pytest.fixture
def registry():
    return SharedRegistry.load()


WORKFORCE_IDS = {
    "software-architect", "backend-developer", "frontend-developer",
    "android-developer", "test-engineer", "code-reviewer", "security-auditor",
    "documentation-specialist", "debugging-specialist", "permission-auditor",
    "ui-ux-designer", "provider-specialist", "context-manager",
}
SHARED_IDS = {"titan", "sage", "database", "devops", "researcher", "optimizer", "automation"}


def test_registry_loads_and_unifies(registry):
    assert len(registry) == len(WORKFORCE_IDS) + len(SHARED_IDS)
    ids = set(registry.ids())
    assert WORKFORCE_IDS <= ids
    assert SHARED_IDS <= ids
    # No duplicate ids.
    assert len(registry.ids()) == len(ids)


def test_gate_roles_are_titan_and_sage_only(registry):
    gates = {s.id for s in registry.gate_roles()}
    assert gates == {"titan", "sage"}
    for spec in registry.gate_roles():
        assert spec.is_gate is True
        assert spec.source == "shared"


def test_no_duplicate_capability_signature(registry):
    # registry.load() already validates; calling again must not raise.
    SharedRegistry.load()


def test_source_attribution(registry):
    workforce_ids = {s.id for s in registry if s.source == "workforce"}
    shared_ids = {s.id for s in registry if s.source == "shared"}
    assert workforce_ids & shared_ids == set()
    assert workforce_ids == WORKFORCE_IDS
    assert shared_ids == SHARED_IDS


def test_by_harness_includes_all_harnesses(registry):
    for harness in ("ash", "opencode", "codex", "antigem"):
        specs = registry.by_harness(harness)
        assert all(harness in s.harnesses for s in specs)
    with pytest.raises(SharedRegistryError):
        registry.by_harness("not-a-harness")


def test_summary_shape(registry):
    summary = registry.summary()
    assert summary["total"] == len(registry)
    assert set(summary["by_source"]) == {"workforce", "shared"}
    assert summary["by_source"]["workforce"] == len(WORKFORCE_IDS)
    assert summary["by_source"]["shared"] == len(SHARED_IDS)
    assert sorted(summary["gate_roles"]) == ["sage", "titan"]
    assert "coordination" in summary["specializations"]
    assert "governance" in summary["specializations"]
