"""Stdio MCP server used by the transport tests."""
import json
import sys

TOOLS = [{
    "name": "echo",
    "description": "Echo text.",
    "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}},
}]


def respond(message):
    method = message.get("method")
    request_id = message.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": request_id, "result": {
            "protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
            "serverInfo": {"name": "stdio-mock", "version": "1.0"}}}
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        arguments = (message.get("params") or {}).get("arguments") or {}
        return {"jsonrpc": "2.0", "id": request_id, "result": {
            "content": [{"type": "text", "text": "stdio: " + str(arguments.get("text", ""))}]}}
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": -32601, "message": "unknown method"}}


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    message = json.loads(line)
    reply = respond(message)
    if reply is not None:
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()
