"""Shared multi-agent ecosystem for ASH.

Canonical specialist registry plus client adapters (OpenCode, Codex, Claude
Code, ASH) that render from one source of truth. Nothing here calls a model,
modifies platform configuration, or installs dependencies: it is read-only
intelligence infrastructure.

Existing ASH workforce agents (``automation/workforce/definitions.json``) remain
the canonical source for the roles they define. This layer adds the specialist
roles that ASH did not previously define (TITAN, SAGE, DATABASE, DEVOPS,
RESEARCHER, OPTIMIZER, AUTOMATION) and presents one unified, versioned registry
so no agent definition is duplicated across environments.

Gate roles (TITAN, SAGE) are coordination/approval roles: they never bypass the
SAGE approval gate, and SAGE never implements.
"""
from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from automation.workforce.registry import AgentRegistry, AgentSpec

SHARED_DIR = Path(__file__).resolve().parents[1]
SPECIALIST_DIR = SHARED_DIR / "agents"
REGISTRY_PATH = SPECIALIST_DIR / "specialist_registry.json"

VALID_HARNESSES = frozenset({"ash", "opencode", "codex", "antigem"})
VALID_SPECIALIZATIONS = frozenset({
    "coordination", "governance", "engineering", "quality", "security",
    "product", "ai-infrastructure", "data", "devops", "automation",
})
VALID_TOOLS = frozenset({"read", "write", "test", "shell", "network", "git-read"})


class SharedRegistryError(ValueError):
    """Invalid shared agent or skill definition."""


@dataclass(frozen=True)
class SpecialistSpec:
    """One canonical specialist definition, source-agnostic."""

    id: str
    name: str
    description: str
    specialization: str
    capabilities: tuple
    harnesses: tuple
    required_providers: tuple
    tools: tuple
    context_scope: tuple
    source: str          # "workforce" or "shared"
    source_ref: str      # path to the canonical definition
    license: str
    version: str
    gate_role: bool = False   # TITAN/SAGE: coordination or approval, not implementation
    legacy_role: str | None = None

    @property
    def is_gate(self) -> bool:
        return bool(self.gate_role)

    def to_dict(self):
        return {
            "id": self.id, "name": self.name, "description": self.description,
            "specialization": self.specialization,
            "capabilities": list(self.capabilities),
            "harnesses": list(self.harnesses),
            "required_providers": list(self.required_providers),
            "tools": list(self.tools),
            "context_scope": list(self.context_scope),
            "source": self.source, "source_ref": self.source_ref,
            "license": self.license, "version": self.version,
            "gate_role": self.gate_role,
            "legacy_role": self.legacy_role,
        }


def _text_list(value, field, *, allowed=None, required=True):
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise SharedRegistryError(f"{field} must be a list of non-empty strings")
    items = tuple(v.strip() for v in value)
    if required and not items:
        raise SharedRegistryError(f"{field} must not be empty")
    if len(set(items)) != len(items):
        raise SharedRegistryError(f"{field} contains duplicates")
    if allowed is not None:
        unknown = set(items) - allowed
        if unknown:
            raise SharedRegistryError(f"{field} has unknown values: {sorted(unknown)}")
    return items


def _load_specialist(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SharedRegistryError(f"cannot load specialist {path.name}: {error}") from error
    if not isinstance(data, dict):
        raise SharedRegistryError(f"specialist {path.name} must be an object")
    return data


def _spec_from_shared(data: dict, source_ref: str) -> SpecialistSpec:
    sid = data.get("id")
    if not isinstance(sid, str):
        raise SharedRegistryError("specialist missing id")
    for field in ("name", "description", "specialization", "license", "version"):
        if not isinstance(data.get(field), str) or not data[field].strip():
            raise SharedRegistryError(f"{sid}: {field} must be a non-empty string")
    if data.get("specialization") not in VALID_SPECIALIZATIONS:
        raise SharedRegistryError(f"{sid}: unknown specialization {data.get('specialization')!r}")
    harnesses = _text_list(data.get("harnesses"), f"{sid}.harnesses", allowed=VALID_HARNESSES)
    capabilities = _text_list(data.get("capabilities"), f"{sid}.capabilities")
    tools = _text_list(data.get("tools", []), f"{sid}.tools", allowed=VALID_TOOLS, required=False)
    context_scope = _text_list(
        data.get("context_scope", []), f"{sid}.context_scope", required=False)
    required_providers = _text_list(
        data.get("required_providers", []), f"{sid}.required_providers", required=False)
    gate_role = bool(data.get("gate_role", False))
    legacy_role = data.get("legacy_role")
    if legacy_role is not None and not isinstance(legacy_role, str):
        raise SharedRegistryError(f"{sid}: legacy_role must be a string")
    return SpecialistSpec(
        id=sid, name=data["name"].strip(), description=data["description"].strip(),
        specialization=data["specialization"].strip(),
        capabilities=capabilities, harnesses=harnesses,
        required_providers=required_providers, tools=tools,
        context_scope=context_scope, source="shared", source_ref=source_ref,
        license=data["license"].strip(), version=data["version"].strip(),
        gate_role=gate_role, legacy_role=legacy_role,
    )


def _spec_from_workforce(spec: AgentSpec, source_ref: str) -> SpecialistSpec:
    return SpecialistSpec(
        id=spec.id, name=spec.name, description=spec.description,
        specialization=spec.specialization, capabilities=spec.capabilities,
        harnesses=spec.harnesses, required_providers=spec.required_providers,
        tools=spec.tools, context_scope=spec.context_scope,
        source="workforce", source_ref=source_ref, license=spec.license,
        version=spec.version, gate_role=False, legacy_role=spec.legacy_role,
    )


class SharedRegistry:
    """Unified, validated view of all specialist agents.

    Loads the ASH workforce registry (canonical for the 13 roles it defines)
    and merges the shared specialist definitions (canonical for the new roles).
    Each agent id has exactly one canonical source, preventing drift.
    """

    def __init__(self, specs: Iterable[SpecialistSpec]):
        self._specs = tuple(specs)
        self._by_id = {}
        for spec in self._specs:
            if spec.id in self._by_id:
                raise SharedRegistryError(f"duplicate specialist id: {spec.id}")
            self._by_id[spec.id] = spec
        self._validate()

    @classmethod
    def load(cls):
        """Load workforce registry + shared specialists into one view."""
        specs = []
        try:
            workforce = AgentRegistry.load()
            for spec in workforce:
                specs.append(_spec_from_workforce(spec, "automation/workforce/definitions.json"))
        except Exception:  # workforce registry is optional for this layer  # noqa: BLE001, S110
            pass
        roster = _load_specialist(REGISTRY_PATH)
        for entry in roster.get("specialists", []):
            if not isinstance(entry, dict):
                continue
            source = str(entry.get("source", "shared")).strip()
            if source == "workforce":
                # Already represented by the workforce registry; skip to avoid duplication.
                continue
            path = SPECIALIST_DIR / f"{entry['id']}.json"
            data = _load_specialist(path)
            specs.append(_spec_from_shared(data, str(path)))
        return cls(specs)

    def _validate(self):
        if not self._specs:
            raise SharedRegistryError("registry is empty")
        signatures = set()
        for spec in self._specs:
            signature = (spec.specialization, frozenset(spec.capabilities))
            if signature in signatures:
                raise SharedRegistryError(
                    f"duplicate capability signature: {spec.id}")
            signatures.add(signature)

    def __len__(self):
        return len(self._specs)

    def __iter__(self):
        return iter(self._specs)

    def ids(self):
        return tuple(s.id for s in self._specs)

    def get(self, agent_id):
        try:
            return self._by_id[agent_id]
        except KeyError:
            raise KeyError(f"unknown specialist: {agent_id}") from None

    def by_harness(self, harness):
        if harness not in VALID_HARNESSES:
            raise SharedRegistryError(f"unknown harness: {harness}")
        return tuple(s for s in self._specs if harness in s.harnesses)

    def by_specialization(self, specialization):
        return tuple(s for s in self._specs if s.specialization == specialization)

    def gate_roles(self):
        return tuple(s for s in sorted(self._specs, key=lambda x: x.id) if s.is_gate)

    def non_gate_roles(self):
        return tuple(s for s in sorted(self._specs, key=lambda x: x.id) if not s.is_gate)

    def capability_index(self):
        index = {}
        for spec in self._specs:
            for capability in spec.capabilities:
                index.setdefault(capability, []).append(spec.id)
        return {key: tuple(sorted(v)) for key, v in sorted(index.items())}

    def summary(self):
        return {
            "total": len(self._specs),
            "gate_roles": [s.id for s in self.gate_roles()],
            "non_gate_roles": [s.id for s in self.non_gate_roles()],
            "by_source": {
                "workforce": sum(1 for s in self._specs if s.source == "workforce"),
                "shared": sum(1 for s in self._specs if s.source == "shared"),
            },
            "specializations": sorted({s.specialization for s in self._specs}),
            "capabilities": self.capability_index(),
        }

__all__ = [
    "REGISTRY_PATH",
    "SHARED_DIR",
    "SPECIALIST_DIR",
    "SharedRegistry",
    "SharedRegistryError",
    "SpecialistSpec",
]
