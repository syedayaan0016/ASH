"""Capability routing: user intent -> discovered MCP tools.

A capability is an intent-level concept ("video editing", "YouTube
publishing"). It only ever resolves to tools that were really discovered from
a connected server: a capability with no discovered tool is reported as
unavailable, never invented.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from mcp_hub.registry import MCPRegistry, ToolRecord

CATALOG_PATH = Path(__file__).resolve().parent / "capabilities.json"
_WORD_RE = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list:
    return _WORD_RE.findall(str(text).lower())


@dataclass(frozen=True)
class Capability:
    id: str
    studio: str
    label: str
    description: str
    keywords: tuple
    tool_patterns: tuple
    server_hints: tuple
    permission: str = "write"

    @classmethod
    def from_dict(cls, data):
        return cls(
            id=str(data["id"]), studio=str(data.get("studio", "")),
            label=str(data.get("label", data["id"])),
            description=str(data.get("description", "")),
            keywords=tuple(str(k).lower() for k in data.get("keywords", [])),
            tool_patterns=tuple(str(p) for p in data.get("tool_patterns", [])),
            server_hints=tuple(str(s) for s in data.get("server_hints", [])),
            permission=str(data.get("permission", "write")),
        )


@dataclass
class CapabilityMatch:
    capability: Capability
    score: int
    tools: list = field(default_factory=list)

    @property
    def available(self) -> bool:
        return bool(self.tools)

    def public_dict(self) -> dict:
        return {
            "id": self.capability.id,
            "studio": self.capability.studio,
            "label": self.capability.label,
            "permission": self.capability.permission,
            "score": self.score,
            "available": self.available,
            "tools": [f"{tool.server}:{tool.name}" for tool in self.tools[:8]],
        }


def load_catalog(path: Path | None = None) -> list:
    source = Path(path) if path else CATALOG_PATH
    data = json.loads(source.read_text(encoding="utf-8"))
    entries = data.get("capabilities", []) if isinstance(data, dict) else []
    return [Capability.from_dict(entry) for entry in entries if isinstance(entry, dict)]


class CapabilityRouter:
    def __init__(self, registry: MCPRegistry, capabilities=None):
        self.registry = registry
        self.capabilities = list(capabilities) if capabilities is not None else load_catalog()

    # -- resolution ------------------------------------------------------
    def tools_for(self, capability: Capability) -> list:
        available = self.registry.all_tools()
        if not capability.tool_patterns:
            return [tool for tool in available if tool.server in capability.server_hints]
        hinted = [tool for tool in available if tool.server in capability.server_hints]
        others = [tool for tool in available if tool.server not in capability.server_hints]
        ordered = hinted + others
        matched = []
        for tool in ordered:
            for pattern in capability.tool_patterns:
                try:
                    if re.search(pattern, tool.name):
                        matched.append(tool)
                        break
                except re.error:
                    continue
        # Prefer hinted servers, then a stable name order.
        matched.sort(key=lambda tool: (
            capability.server_hints.index(tool.server)
            if tool.server in capability.server_hints else len(capability.server_hints),
            tool.name,
        ))
        return matched

    def match(self, intent: str, *, limit: int = 6) -> list:
        tokens = set(_tokens(intent))
        lowered = str(intent).lower()
        matches = []
        for capability in self.capabilities:
            score = 0
            for keyword in capability.keywords:
                if " " in keyword:
                    if keyword in lowered:
                        score += 3
                elif keyword in tokens:
                    score += 2
                elif len(keyword) >= 4 and keyword in lowered:
                    score += 1
            if score <= 0:
                continue
            tools = self.tools_for(capability)
            score += min(len(tools), 3)
            matches.append(CapabilityMatch(capability, score, tools))
        matches.sort(key=lambda item: (-item.score, item.capability.id))
        return matches[:limit]

    def best_tool(self, intent: str) -> ToolRecord | None:
        for match in self.match(intent):
            if match.tools:
                return match.tools[0]
        return None

    def find_tools(self, query: str, *, limit: int = 10) -> list:
        words = set(_tokens(query))
        scored = []
        for tool in self.registry.all_tools():
            name = tool.name.lower()
            text = tool.description.lower()
            score = sum(3 for word in words if word in name)
            score += sum(1 for word in words if word in text and word not in name)
            if score:
                scored.append((score, tool))
        scored.sort(key=lambda item: (-item[0], item[1].server, item[1].name))
        return [tool for _, tool in scored[:limit]]

    def public_capabilities(self) -> list:
        result = []
        for capability in self.capabilities:
            tools = self.tools_for(capability)
            result.append({
                "id": capability.id, "studio": capability.studio,
                "label": capability.label, "permission": capability.permission,
                "available": bool(tools),
                "tool_count": len(tools),
                "servers": sorted({tool.server for tool in tools}),
            })
        return result
