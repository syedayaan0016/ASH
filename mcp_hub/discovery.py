"""Tool discovery: connect to each enabled server, list tools, detect drift.

Descriptions and schemas come back from servers and are therefore untrusted
metadata. They are sanitised and stored, never executed.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from mcp_hub.client import MCPClient
from mcp_hub.protocol import MCPError
from mcp_hub.registry import MCPRegistry, RegistryError

MAX_PARALLEL_DISCOVERY = 4


@dataclass
class ServerDiscovery:
    server: str
    ok: bool
    tool_count: int = 0
    changes: dict = field(default_factory=dict)
    error: str = ""
    duration_ms: int = 0
    protocol_version: str = ""

    def public_dict(self) -> dict:
        return {
            "server": self.server, "ok": self.ok, "tool_count": self.tool_count,
            "changes": self.changes, "error": self.error,
            "duration_ms": self.duration_ms, "protocol_version": self.protocol_version,
        }


@dataclass
class DiscoveryReport:
    servers: list
    started_at: float
    finished_at: float

    @property
    def ok_count(self) -> int:
        return sum(1 for item in self.servers if item.ok)

    def public_dict(self) -> dict:
        return {
            "ok_count": self.ok_count,
            "server_count": len(self.servers),
            "duration_ms": int((self.finished_at - self.started_at) * 1000),
            "servers": [item.public_dict() for item in self.servers],
        }


class DiscoveryService:
    def __init__(self, registry: MCPRegistry, *, parallel: int = MAX_PARALLEL_DISCOVERY):
        self.registry = registry
        self.parallel = max(1, min(int(parallel), MAX_PARALLEL_DISCOVERY))

    def _discover_one(self, name: str) -> ServerDiscovery:
        started = time.monotonic()
        config = self.registry.get(name)
        if not config.enabled:
            return ServerDiscovery(server=name, ok=False, error="server is disabled")
        client = MCPClient(config)
        try:
            client.connect()
            tools = client.list_tools()
            changes = self.registry.merge_tools(name, tools)
            info = client.server_info if isinstance(client.server_info, dict) else {}
            self.registry.record_health(
                name, ok=True, detail=f"protocol {client.protocol_version}",
                tool_count=len(tools),
                server_version=str(info.get("version", "")),
            )
            return ServerDiscovery(
                server=name, ok=True, tool_count=len(tools), changes=changes,
                duration_ms=int((time.monotonic() - started) * 1000),
                protocol_version=client.protocol_version,
            )
        except (MCPError, RegistryError, OSError, ValueError) as error:
            detail = str(error)[:300]
            self.registry.record_health(name, ok=False, detail=detail)
            return ServerDiscovery(
                server=name, ok=False, error=detail,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        finally:
            client.close()

    def refresh(self, names=None) -> DiscoveryReport:
        started = time.time()
        selected = [self.registry.get(name) for name in (names or self.registry.names())]
        selected = [server.name for server in selected if server.enabled]
        if not selected:
            return DiscoveryReport([], started, time.time())
        with ThreadPoolExecutor(max_workers=self.parallel) as pool:
            results = list(pool.map(self._discover_one, selected))
        return DiscoveryReport(results, started, time.time())

    def probe(self, name: str) -> ServerDiscovery:
        return self._discover_one(name)
