"""Minimal MCP / JSON-RPC 2.0 message helpers.

Only the parts ASH needs as a client: request and notification framing,
response unwrapping and typed errors. No server implementation.
"""
from __future__ import annotations

import itertools
import json
import threading

PROTOCOL_VERSION = "2025-06-18"
CLIENT_NAME = "ASH"
CLIENT_VERSION = "1.0.1"

_TOOL_NAME_LIMIT = 128

_ids = itertools.count(1)
_ids_lock = threading.Lock()


def next_id() -> int:
    with _ids_lock:
        return next(_ids)


class MCPError(RuntimeError):
    """Base error for the MCP layer."""


class MCPTransportError(MCPError):
    """The transport failed (connection, timeout, HTTP status, process exit)."""


class MCPProtocolError(MCPError):
    """The peer sent something that is not a valid JSON-RPC/MCP message."""


class MCPToolError(MCPError):
    """The server reported a tool-level failure (``isError``)."""

    def __init__(self, message: str, *, tool: str = "", content=None):
        super().__init__(message)
        self.tool = tool
        self.content = content or []


class JSONRPCError(MCPError):
    """A JSON-RPC error object returned by the server."""

    def __init__(self, code: int, message: str, data=None):
        super().__init__(f"JSON-RPC error {code}: {message}")
        self.code = code
        self.message = message
        self.data = data


def request(method: str, params=None, *, request_id=None) -> dict:
    message = {"jsonrpc": "2.0", "id": request_id if request_id is not None else next_id(),
               "method": method}
    if params is not None:
        message["params"] = params
    return message


def notification(method: str, params=None) -> dict:
    message = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        message["params"] = params
    return message


def unwrap(message, *, expected_id=None):
    """Return the result of a JSON-RPC response or raise a typed error."""
    if not isinstance(message, dict):
        raise MCPProtocolError("response is not a JSON object")
    if message.get("jsonrpc") != "2.0":
        raise MCPProtocolError("response is not JSON-RPC 2.0")
    if "error" in message:
        error = message.get("error") or {}
        if not isinstance(error, dict):
            raise MCPProtocolError("malformed JSON-RPC error object")
        raise JSONRPCError(
            int(error.get("code", -1)),
            str(error.get("message", "unknown error"))[:500],
            error.get("data"),
        )
    if expected_id is not None and message.get("id") != expected_id:
        raise MCPProtocolError("response id does not match the request")
    if "result" not in message:
        raise MCPProtocolError("response has neither result nor error")
    return message["result"]


def is_valid_tool_name(name) -> bool:
    """Tool names are used in logs and plans: keep them to a safe alphabet."""
    if not isinstance(name, str) or not name or len(name) > _TOOL_NAME_LIMIT:
        return False
    return all(ch.isalnum() or ch in "_.-" for ch in name)


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
