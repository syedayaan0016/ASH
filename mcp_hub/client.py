"""MCP client: connect, discover tools, call tools, close.

One client instance talks to one server. It is deliberately small: the
registry owns server metadata, the discovery service owns caching, and the
orchestrator owns permissions and workflow state.
"""
from __future__ import annotations

import threading

from mcp_hub import protocol
from mcp_hub.protocol import (
    JSONRPCError,
    MCPProtocolError,
    MCPToolError,
    MCPTransportError,
)
from mcp_hub.security import redact_secrets
from mcp_hub.transport import HttpTransport, StdioTransport

_MAX_PAGES = 50


def create_transport(config):
    if config.transport == "http":
        return HttpTransport(config.url or "", headers=config.headers_for_request(),
                             timeout=config.timeout)
    if config.transport == "stdio":
        return StdioTransport(config.command, env=config.env_for_process(),
                              cwd=config.cwd, timeout=config.timeout)
    raise MCPTransportError(f"unsupported transport: {config.transport!r}")


def text_content(result) -> str:
    """Join the text blocks of a tools/call result."""
    if not isinstance(result, dict):
        return ""
    parts = []
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text", "")))
    return "\n".join(parts)


class MCPClient:
    """A single MCP server connection."""

    def __init__(self, config):
        self.config = config
        self.server_info: dict = {}
        self.capabilities: dict = {}
        self.instructions = ""
        self.protocol_version = ""
        self._transport = None
        self._lock = threading.Lock()
        self._connected = False

    # -- lifecycle -------------------------------------------------------
    def connect(self):
        with self._lock:
            if self._connected:
                return self
            transport = create_transport(self.config)
            self._transport = transport
            try:
                response = transport.send(protocol.request("initialize", {
                    "protocolVersion": protocol.PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {
                        "name": protocol.CLIENT_NAME,
                        "version": protocol.CLIENT_VERSION,
                    },
                }))
                result = protocol.unwrap(response)
                if not isinstance(result, dict):
                    raise MCPProtocolError("initialize result is not an object")
                self.protocol_version = str(result.get("protocolVersion", ""))
                self.server_info = result.get("serverInfo") or {}
                self.capabilities = result.get("capabilities") or {}
                instructions = result.get("instructions")
                self.instructions = instructions[:4000] if isinstance(instructions, str) else ""
                if hasattr(transport, "protocol_version"):
                    transport.protocol_version = self.protocol_version
                transport.send(protocol.notification("notifications/initialized"))
            except Exception as error:
                # A failed handshake must not leak the child process: the
                # client never reaches the pool that would close it.
                self._transport = None
                self._connected = False
                try:
                    transport.close()
                except Exception:  # noqa: BLE001 - keep the original error
                    pass
                if isinstance(transport, StdioTransport):
                    # The child's own last words explain failures like a
                    # missing runtime far better than "closed its output".
                    # Redacted: server stderr is untrusted and may echo secrets.
                    tail = [redact_secrets(line) for line in transport.stderr_tail()[-5:]]
                    tail = [line for line in tail if line.strip()]
                    if tail:
                        raise MCPTransportError(
                            f"{error} | server stderr: " + " / ".join(tail)
                        ) from error
                raise
            self._connected = True
            return self

    def close(self) -> None:
        with self._lock:
            if self._transport is not None:
                self._transport.close()
            self._transport = None
            self._connected = False

    def __enter__(self):
        return self.connect()

    def __exit__(self, *exc_info):
        self.close()

    # -- operations ------------------------------------------------------
    def _require_transport(self):
        if self._transport is None or not self._connected:
            raise MCPTransportError("client is not connected")
        return self._transport

    def ping(self):
        return protocol.unwrap(self._require_transport().send(protocol.request("ping")))

    def list_tools(self) -> list:
        transport = self._require_transport()
        tools = []
        seen = set()
        cursor = None
        for _ in range(_MAX_PAGES):
            params = {"cursor": cursor} if cursor else {}
            result = protocol.unwrap(transport.send(protocol.request("tools/list", params)))
            page = result.get("tools") if isinstance(result, dict) else None
            if not isinstance(page, list):
                raise MCPProtocolError("tools/list result has no tools array")
            for tool in page:
                if not isinstance(tool, dict):
                    continue
                name = tool.get("name")
                if not protocol.is_valid_tool_name(name) or name in seen:
                    continue
                seen.add(name)
                tools.append(tool)
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return tools

    def call_tool(self, name: str, arguments: dict | None = None):
        if not protocol.is_valid_tool_name(name):
            raise MCPProtocolError("invalid tool name")
        arguments = arguments or {}
        if not isinstance(arguments, dict):
            raise MCPProtocolError("tool arguments must be an object")
        response = self._require_transport().send(protocol.request("tools/call", {
            "name": name,
            "arguments": arguments,
        }))
        result = protocol.unwrap(response)
        if not isinstance(result, dict):
            raise MCPProtocolError("tools/call result is not an object")
        if result.get("isError"):
            raise MCPToolError(text_content(result) or "tool reported an error",
                               tool=name, content=result.get("content"))
        return result

    def describe(self) -> dict:
        return {
            "server": self.config.name,
            "transport": self.config.transport,
            "protocol_version": self.protocol_version,
            "server_info": self.server_info,
            "capabilities": sorted(self.capabilities) if isinstance(self.capabilities, dict) else [],
        }


__all__ = ["JSONRPCError", "MCPClient", "create_transport", "text_content"]
