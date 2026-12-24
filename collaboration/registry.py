"""Merge SharedRegistry specs with persisted runtime state for the
AI Collaboration Bridge.

Responsibilities:
- Load the canonical SharedRegistry (20 specialists from shared/agents/)
- Persist runtime overrides (enabled/disabled, provider/model per agent)
- Expose a read-only view for the engine and gateway.
- Never grant capabilities not present in the shared specs.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from shared.agents import SharedRegistry, SpecialistSpec  # type: ignore


# ---------------------------------------------------------------------------
# Persisted runtime state paths
# ---------------------------------------------------------------------------

DEFAULT_RUNTIME_STATE = Path(__file__).resolve().parents[1] / "automation" / "state" / "collaboration_state.json"
RUNTIME_STATE_PATH = Path(os.environ.get("COLLABORATION_RUNTIME_STATE", DEFAULT_RUNTIME_STATE))


def _ensure_state_dir() -> None:
    RUNTIME_STATE_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)


def _load_json(path: Path) -> Dict[str, Any]:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def _save_json(path: Path, data: Dict[str, Any]) -> None:
    _ensure_state_dir()
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# SharedRegistry bootstrap
# ---------------------------------------------------------------------------

_shared_registry_cache: Optional[SharedRegistry] = None


def shared_registry() -> SharedRegistry:
    """Return the canonical SharedRegistry (20 specialists), loaded once."""
    global _shared_registry_cache
    if _shared_registry_cache is None:
        _shared_registry_cache = SharedRegistry.load()
    return _shared_registry_cache


# ---------------------------------------------------------------------------
# Runtime overrides (enabled/disabled, provider/model per agent)
# ---------------------------------------------------------------------------

_runtime_overrides_cache: Optional[Dict[str, Dict[str, Any]]] = None


def _load_runtime_overrides() -> Dict[str, Dict[str, Any]]:
    """Load persisted runtime overrides from the state file."""
    global _runtime_overrides_cache
    if _runtime_overrides_cache is not None:
        return _runtime_overrides_cache
    data = _load_json(RUNTIME_STATE_PATH)
    _runtime_overrides_cache = data
    return data


def _save_runtime_overrides(data: Dict[str, Dict[str, Any]]) -> None:
    """Persist runtime overrides to the state file."""
    global _runtime_overrides_cache
    _runtime_overrides_cache = data
    _save_json(RUNTIME_STATE_PATH, data)


def get_agent_enabled(agent_id: str) -> bool:
    """Return whether *agent_id* is enabled in runtime overrides.

    The SharedRegistry definition is always the source of truth for
    capabilities/constraints; this function only reads the per-agent
    enable/disable flag.
    """
    overrides = _load_runtime_overrides()
    spec = overrides.get(agent_id)
    if spec is None:
        return True  # not overridden → enabled by default
    return bool(spec.get("enabled", True))


def set_agent_enabled(agent_id: str, enabled: bool) -> None:
    """Persist an enable/disable flag for *agent_id*.

    The flag is stored alongside the SharedRegistry spec; it does not
    add or remove capabilities.
    """
    overrides = _load_runtime_overrides()
    overrides[agent_id] = {"enabled": bool(enabled)}
    _save_runtime_overrides(overrides)


# ---------------------------------------------------------------------------
# Provider / model assignment per agent (persisted)
# ---------------------------------------------------------------------------

_provider_model_cache: Optional[Dict[str, Dict[str, str]]] = None


def _load_provider_models() -> Dict[str, Dict[str, str]]:
    global _provider_model_cache
    if _provider_model_cache is not None:
        return _provider_model_cache
    data = _load_json(Path(__file__.replace("registry.py", "provider_models.json")))
    _provider_model_cache = data
    return data


def _save_provider_models(data: Dict[str, Dict[str, str]]) -> None:
    global _provider_model_cache
    _provider_model_cache = data
    _save_json(Path(__file__.replace("registry.py", "provider_models.json")), data)


def get_provider_model(agent_id: str, default_model: Optional[str] = None) -> Optional[str]:
    """Return the assigned provider/model for *agent_id*, or *default_model*."""
    models = _load_provider_models()
    entry = models.get(agent_id)
    if entry is None:
        return default_model
    return entry.get("model")


def set_provider_model(agent_id: str, model: str) -> None:
    """Persist the provider/model assignment for *agent_id*."""
    models = _load_provider_models()
    models[agent_id] = {"model": model}
    _save_provider_models(models)


# ---------------------------------------------------------------------------
# Public API: agent capability view (read-only, merged)
# ---------------------------------------------------------------------------

def agent_capability_view(agent_id: str) -> Optional[Dict[str, Any]]:
    """Read-only view of an agent's capability package.

    Merges the SharedRegistry SpecialistSpec with any runtime overrides
    (enabled flag only; no new capabilities are injected).

    Returns None if the agent_id is unknown in the SharedRegistry.
    """
    registry = shared_registry()
    try:
        spec = registry.get(agent_id)
    except KeyError:
        return None

    enabled = get_agent_enabled(agent_id)

    return {
        "id": spec.id,
        "name": spec.name,
        "description": spec.description,
        "specialization": spec.specialization,
        "capabilities": list(spec.capabilities),
        "tools": list(spec.tools),
        "context_scope": list(spec.context_scope),
        "harnesses": list(spec.harnesses),
        "required_providers": list(spec.required_providers),
        "gate_role": spec.is_gate,
        "enabled": enabled,
        "source": spec.source,
        "version": spec.version,
    }


# ---------------------------------------------------------------------------
# Convenience: list all agents with their merged view
# ---------------------------------------------------------------------------

def all_agents_view() -> Dict[str, Dict[str, Any]]:
    """Return a dict of agent_id → merged capability view for all 20 specialists."""
    registry = shared_registry()
    result: Dict[str, Dict[str, Any]] = {}
    for spec in registry._specs:  # noqa: SLF001  # intentional: iterating internal list
        aid = spec.id
        result[aid] = agent_capability_view(aid)
    return result


# ---------------------------------------------------------------------------
# Policy enforcement: gate role check
# ---------------------------------------------------------------------------

def is_gate_role(agent_id: str) -> bool:
    """Return True if *agent_id* has a gate_role (TITAN/SAGE).

    Gate roles cannot implement/code their own changes; they may only
    audit, approve, delegate and verify.
    """
    view = agent_capability_view(agent_id)
    if view is None:
        return False
    return view.get("gate_role", False)


# ---------------------------------------------------------------------------
# Runtime state bootstrap: initialise from SharedRegistry on first import
# ---------------------------------------------------------------------------

def bootstrap_runtime_state() -> None:
    """Initialize the runtime state file from the SharedRegistry on first import.

    This ensures the JSON state files exist and are in sync with the
    canonical 20-specialist definitions. Idempotent; safe to call multiple
    times.
    """
    _ensure_state_dir()
    overrides = _load_json(RUNTIME_STATE_PATH)

    # Ensure every SharedRegistry specialist has an entry
    registry = shared_registry()
    for spec in registry._specs:  # noqa: SLF001
        aid = spec.id
        if aid not in overrides:
            overrides[aid] = {"enabled": True, "model": None}
    _save_json(RUNTIME_STATE_PATH, overrides)

    # Ensure provider-models JSON exists
    models_path = Path(__file__.replace("registry.py", "provider_models.json"))
    if not models_path.is_file():
        models_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        models_path.write_text("{}", encoding="utf-8")