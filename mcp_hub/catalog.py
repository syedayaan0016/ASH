"""Read-only shared agent / skill / MCP catalog.

Loads ``agent_skill_catalog.json`` (a static, secret-free record of the
repositories researched for the ASH multi-agent ecosystem expansion) and
exposes read-only query helpers. Nothing here is installed, wired, executed,
or sent over the network: it is a reference layer for the shared agent/skill
architecture, not a plugin manager.

The catalog never modifies ASH configuration and never introduces a
dependency. Use it to answer "what exists, under what licence, with what
compatibility and adoption status" before any integration decision.
"""
from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

CATALOG_PATH = Path(__file__).resolve().parent / "agent_skill_catalog.json"

VALID_CLIENTS = frozenset({"antigem", "opencode", "codex", "claude_code"})
VALID_ADOPTION = frozenset({
    "adopt", "candidate", "gate", "do-not-adopt", "reference-patterns", "reference",
})


class CatalogError(ValueError):
    """Invalid or unreadable catalog file."""


_KNOWN_ENTRY_FIELDS = (
    "id", "source", "description", "licence", "compatibility",
    "adoption", "adoption_reason", "notes",
)


@dataclass(frozen=True)
class CatalogEntry:
    """One catalog item (server, agent or skill).

    Extra fields recorded in the source file are preserved in ``raw`` and
    are not part of the typed entry, so the catalog can evolve without
    changing this class.
    """

    id: str
    source: str
    description: str
    licence: str
    compatibility: dict
    adoption: str
    adoption_reason: str
    notes: str = ""
    raw: dict = None  # type: ignore[assignment]

    @classmethod
    def from_source(cls, id: str, item: dict) -> CatalogEntry:
        data = {key: item.get(key) for key in _KNOWN_ENTRY_FIELDS if key != "id"}
        # Agents and skills are OpenCode-native reference patterns, not
        # servers ASH adopts directly; default their adoption accordingly.
        if not data.get("adoption"):
            data["adoption"] = "reference-patterns"
        data["id"] = str(item.get("id", id))
        entry = cls(**data)
        object.__setattr__(entry, "raw", dict(item))
        return entry

    def __post_init__(self):
        if self.adoption not in VALID_ADOPTION:
            raise CatalogError(
                f"invalid adoption status {self.adoption!r} for {self.id!r}"
            )
        bad = [c for c in self.compatibility if c not in VALID_CLIENTS]
        if bad:
            raise CatalogError(
                f"unknown client keys {bad} in compatibility for {self.id!r}"
            )


@dataclass(frozen=True)
class Catalog:
    """In-memory, read-only view of the catalog."""

    servers: dict
    agents: dict
    skills: dict
    studio_map: dict
    existing_ash_integrations: dict
    guards: list
    version: int
    researched_at: str

    def server(self, id: str) -> CatalogEntry | None:
        return self._entry(self.servers, id)

    def agent(self, id: str) -> CatalogEntry | None:
        return self._entry(self.agents, id)

    def skill(self, id: str) -> CatalogEntry | None:
        return self._entry(self.skills, id)

    def _entry(self, section: dict, id: str) -> CatalogEntry | None:
        item = section.get(id)
        return CatalogEntry.from_source(id, item) if isinstance(item, dict) else None

    def servers_for_client(self, client: str) -> list:
        """Server ids that list the client as compatible (not 'not applicable')."""
        if client not in VALID_CLIENTS:
            raise CatalogError(f"unknown client {client!r}")
        result = []
        for id, entry in self.servers.items():
            compat = entry.get("compatibility", {}) if isinstance(entry, dict) else {}
            value = str(compat.get(client, ""))
            if value and value != "not applicable":
                result.append(id)
        return sorted(result)

    def by_adoption(self, adoption: str) -> dict:
        """Group entry ids (servers, agents, skills) by adoption status."""
        if adoption not in VALID_ADOPTION:
            raise CatalogError(f"unknown adoption status {adoption!r}")
        result = {"servers": [], "agents": [], "skills": []}
        for section, key in (
            (self.servers, "servers"),
            (self.agents, "agents"),
            (self.skills, "skills"),
        ):
            for id, entry in section.items():
                if not isinstance(entry, dict):
                    continue
                effective = entry.get("adoption") or "reference-patterns"
                if effective == adoption:
                    result[key].append(id)
        for k, value in result.items():
            result[k] = sorted(value)
        return result

    def summary(self) -> dict:
        """Public, secret-free summary of the catalog."""
        return {
            "version": self.version,
            "researched_at": self.researched_at,
            "server_count": len(self.servers),
            "agent_count": len(self.agents),
            "skill_count": len(self.skills),
            "servers": {id: self._public(e) for id, e in self.servers.items()},
            "agents": {id: self._public(e) for id, e in self.agents.items()},
            "skills": {id: self._public(e) for id, e in self.skills.items()},
            "adoption": {
                adoption: self.by_adoption(adoption) for adoption in VALID_ADOPTION
            },
            "guards": list(self.guards),
        }

    @staticmethod
    def _public(entry: dict) -> dict:
        if not isinstance(entry, dict):
            return {}
        return {
            "id": entry.get("id"),
            "source": entry.get("source"),
            "description": entry.get("description"),
            "licence": entry.get("licence"),
            "adoption": entry.get("adoption"),
            "compatibility": entry.get("compatibility"),
            "android_termux": entry.get("android_termux"),
            "adoption_reason": entry.get("adoption_reason"),
        }


def load_catalog(path: Path | str | None = None) -> Catalog:
    """Load and validate the catalog from disk (read-only)."""
    source = Path(path) if path else CATALOG_PATH
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CatalogError(f"cannot read catalog {source.name}: {error}") from error
    if not isinstance(data, dict):
        raise CatalogError(f"catalog {source.name} must be an object")

    def _as_dict(section, key):
        value = data.get(key)
        if value is None:
            return {}
        if isinstance(value, dict):
            return value
        if isinstance(value, list):
            result = {}
            for item in value:
                if not isinstance(item, dict):
                    raise CatalogError(
                        f"catalog {key} entries must be objects")
                entry_id = item.get("id")
                if not entry_id:
                    raise CatalogError(
                        f"catalog {key} list entries need an id field")
                result[str(entry_id)] = item
            return result
        raise CatalogError(f"catalog {key} must be an object or a list")

    servers = _as_dict(data, "servers")
    agents = _as_dict(data, "agents")
    skills = _as_dict(data, "skills")
    return Catalog(
        servers=servers,
        agents=agents,
        skills=skills,
        studio_map=data.get("studio_map") or {},
        existing_ash_integrations=data.get("existing_ash_integrations") or {},
        guards=list(data.get("guards") or []),
        version=int(data.get("version") or 1),
        researched_at=str(data.get("researched_at") or ""),
    )


def iter_all(catalog: Catalog) -> Iterable[tuple]:
    """Yield (kind, id, entry_dict) for every catalog entry."""
    for kind, section in (("server", catalog.servers), ("agent", catalog.agents),
                          ("skill", catalog.skills)):
        for id, entry in section.items():
            yield kind, id, entry

__all__ = [
    "CATALOG_PATH",
    "VALID_ADOPTION",
    "VALID_CLIENTS",
    "Catalog",
    "CatalogEntry",
    "CatalogError",
    "iter_all",
    "load_catalog",
]
