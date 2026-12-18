"""Canonical ASH agent workforce registry.

One source of truth for workforce agent definitions. Platform adapters
(OpenCode, Codex, AntiGem) render from this registry instead of keeping
independently diverging copies.

This module is metadata only: it performs no network I/O, never calls a
model, never reads secret values and never writes platform configuration
by itself. Exporting is an explicit caller action.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from core.context import MtimeFileCache

REGISTRY_PATH = Path(__file__).resolve().parent / "definitions.json"
_REGISTRY_CACHE = MtimeFileCache(max_entries=8)

HARNESSES = ("ash", "opencode", "codex", "antigem")
CONTEXT_KEYS = frozenset({
    "project_instructions",
    "architecture_docs",
    "task",
    "agent_results",
    "approved_decisions",
    "git_state",
})
# Canonical tool permission vocabulary. Anything else is rejected.
TOOL_NAMES = frozenset({"read", "write", "test", "shell", "network", "git-read"})

_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,63}$")


class RegistryError(ValueError):
    """Raised when workforce definitions are inconsistent or unsafe."""


def _text_list(value, field, *, allowed=None, required=True):
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise RegistryError(f"{field} must be a list of non-empty strings")
    items = tuple(v.strip() for v in value)
    if required and not items:
        raise RegistryError(f"{field} must not be empty")
    if len(set(items)) != len(items):
        raise RegistryError(f"{field} contains duplicates")
    if allowed is not None:
        unknown = set(items) - allowed
        if unknown:
            raise RegistryError(f"{field} has unknown values: {sorted(unknown)}")
    return items


@dataclass(frozen=True)
class AgentSpec:
    """One immutable workforce agent definition."""

    id: str
    name: str
    description: str
    specialization: str
    capabilities: tuple[str, ...]
    harnesses: tuple[str, ...]
    required_providers: tuple[str, ...]
    tools: tuple[str, ...]
    context_scope: tuple[str, ...]
    source: str
    license: str
    source_version: str
    version: str
    legacy_role: str | None = None

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise RegistryError("agent definition must be an object")
        agent_id = data.get("id")
        if not isinstance(agent_id, str) or not _ID_RE.match(agent_id):
            raise RegistryError(f"invalid agent id: {agent_id!r}")
        for field in ("name", "description", "specialization", "source", "license", "source_version", "version"):
            if not isinstance(data.get(field), str) or not data[field].strip():
                raise RegistryError(f"{agent_id}: {field} must be a non-empty string")
        legacy_role = data.get("legacy_role")
        if legacy_role is not None and not isinstance(legacy_role, str):
            raise RegistryError(f"{agent_id}: legacy_role must be a string")
        return cls(
            id=agent_id,
            name=data["name"].strip(),
            description=data["description"].strip(),
            specialization=data["specialization"].strip(),
            capabilities=_text_list(data.get("capabilities"), f"{agent_id}.capabilities"),
            harnesses=_text_list(data.get("harnesses"), f"{agent_id}.harnesses", allowed=set(HARNESSES)),
            required_providers=_text_list(
                data.get("required_providers"), f"{agent_id}.required_providers", required=False),
            tools=_text_list(data.get("tools"), f"{agent_id}.tools", allowed=set(TOOL_NAMES), required=False),
            context_scope=_text_list(
                data.get("context_scope"), f"{agent_id}.context_scope", allowed=set(CONTEXT_KEYS)),
            source=data["source"].strip(),
            license=data["license"].strip(),
            source_version=data["source_version"].strip(),
            version=data["version"].strip(),
            legacy_role=legacy_role,
        )

    def to_dict(self):
        data = {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "specialization": self.specialization,
            "capabilities": list(self.capabilities),
            "harnesses": list(self.harnesses),
            "required_providers": list(self.required_providers),
            "tools": list(self.tools),
            "context_scope": list(self.context_scope),
            "source": self.source,
            "license": self.license,
            "source_version": self.source_version,
            "version": self.version,
        }
        if self.legacy_role is not None:
            data["legacy_role"] = self.legacy_role
        return data

    def supports(self, harness):
        return harness in self.harnesses

    def has_capability(self, capability):
        return capability in self.capabilities

    def allows_tool(self, tool):
        return tool in self.tools

    def may_receive(self, context_key):
        return context_key in self.context_scope


class AgentRegistry:
    """Validated, immutable collection of workforce agents."""

    def __init__(self, specs):
        self._specs = tuple(specs)
        self._by_id = {}
        for spec in self._specs:
            if not isinstance(spec, AgentSpec):
                raise RegistryError("registry entries must be AgentSpec")
            if spec.id in self._by_id:
                raise RegistryError(f"duplicate agent id: {spec.id}")
            self._by_id[spec.id] = spec
        self.validate()

    @classmethod
    def load(cls, path=REGISTRY_PATH):
        path = Path(path)

        def _read():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise RegistryError(f"cannot load workforce registry: {error}") from error
            if not isinstance(data, dict) or data.get("schema") != 1 or not isinstance(data.get("agents"), list):
                raise RegistryError("registry must be an object with schema 1 and an agents list")
            return cls(AgentSpec.from_dict(item) for item in data["agents"])

        if cls is AgentRegistry:
            return _REGISTRY_CACHE.get_or_load(path, _read)
        return _read()

    def validate(self):
        if not self._specs:
            raise RegistryError("registry is empty")
        names = set()
        signatures = set()
        for spec in self._specs:
            if spec.name in names:
                raise RegistryError(f"duplicate agent name: {spec.name}")
            names.add(spec.name)
            # Two agents with the same specialization and capability set add no
            # distinct capability: reject instead of inflating the count.
            signature = (spec.specialization, frozenset(spec.capabilities))
            if signature in signatures:
                raise RegistryError(f"duplicate agent capability signature: {spec.id}")
            signatures.add(signature)
            for capability in spec.capabilities:
                if not re.match(r"^[a-z][a-z0-9-]{1,40}$", capability):
                    raise RegistryError(f"{spec.id}: invalid capability {capability!r}")
        return self

    def __len__(self):
        return len(self._specs)

    def __iter__(self):
        return iter(self._specs)

    def get(self, agent_id):
        try:
            return self._by_id[agent_id]
        except KeyError:
            raise KeyError(f"unknown agent: {agent_id}") from None

    def ids(self):
        return tuple(spec.id for spec in self._specs)

    def by_harness(self, harness):
        if harness not in HARNESSES:
            raise RegistryError(f"unknown harness: {harness}")
        return tuple(spec for spec in self._specs if spec.supports(harness))

    def by_specialization(self, specialization):
        return tuple(spec for spec in self._specs if spec.specialization == specialization)

    def capability_index(self):
        index = {}
        for spec in self._specs:
            for capability in spec.capabilities:
                index.setdefault(capability, []).append(spec.id)
        return {key: tuple(sorted(value)) for key, value in sorted(index.items())}

    def select(self, capabilities, harness=None, limit=3, available_providers=None):
        """Rank agents by capability overlap; never returns unrelated agents."""
        wanted = frozenset(capabilities)
        if not wanted:
            raise RegistryError("select needs at least one capability")
        if harness is not None and harness not in HARNESSES:
            raise RegistryError(f"unknown harness: {harness}")
        providers = None if available_providers is None else frozenset(available_providers)
        ranked = []
        for spec in self._specs:
            if harness is not None and not spec.supports(harness):
                continue
            if providers is not None and not set(spec.required_providers) <= providers:
                continue
            overlap = len(wanted & set(spec.capabilities))
            if overlap:
                ranked.append((-overlap, spec.id, spec))
        # Highest overlap first; id tiebreak keeps the order deterministic.
        ranked.sort(key=lambda item: (item[0], item[1]))
        if limit is not None:
            if not isinstance(limit, int) or limit < 1:
                raise RegistryError("limit must be a positive integer or None")
            ranked = ranked[:limit]
        return tuple(spec for _, _, spec in ranked)

    def health(self, provider_available=None):
        """Per-agent availability from provider presence; unknown stays unknown."""
        report = {}
        for spec in self._specs:
            if provider_available is None or not spec.required_providers:
                state = "unknown" if spec.required_providers else "available"
            else:
                missing = [p for p in spec.required_providers if not provider_available(p)]
                state = "unavailable" if missing else "available"
            report[spec.id] = {
                "state": state,
                "required_providers": list(spec.required_providers),
                "harnesses": list(spec.harnesses),
            }
        return report
