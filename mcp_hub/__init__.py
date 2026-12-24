"""ASH MCP integration hub.

One reusable layer that discovers Model Context Protocol servers, routes
natural-language intent to their tools, plans and executes multi-tool
workflows under explicit permissions, and records verifiable results.

The layer treats every MCP server and every piece of returned content as
untrusted input. It adds no third-party dependency: HTTP and stdio transports
use the Python standard library only.
"""
from mcp_hub.client import MCPClient
from mcp_hub.discovery import DiscoveryService
from mcp_hub.monitor import ExecutionMonitor
from mcp_hub.orchestrator import ExecutionPlan, Step, WorkflowOrchestrator
from mcp_hub.permissions import PermissionLevel, PermissionPolicy
from mcp_hub.registry import MCPRegistry, ServerConfig
from mcp_hub.router import CapabilityRouter
from mcp_hub.service import MCPHubService

__all__ = [
    "CapabilityRouter",
    "DiscoveryService",
    "ExecutionMonitor",
    "ExecutionPlan",
    "MCPClient",
    "MCPHubService",
    "MCPRegistry",
    "PermissionLevel",
    "PermissionPolicy",
    "ServerConfig",
    "Step",
    "WorkflowOrchestrator",
]
