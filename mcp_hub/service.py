"""Facade used by the CLI and the ASH web UI.

One service owns the registry, discovery, routing, permissions, monitoring,
execution and result history. UI code talks only to this facade and receives
secret-free dictionaries.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from mcp_hub.discovery import DiscoveryService
from mcp_hub.monitor import ExecutionMonitor, TaskState
from mcp_hub.orchestrator import ExecutionPlan, Step, WorkflowOrchestrator
from mcp_hub.permissions import PermissionPolicy
from mcp_hub.planner import NaturalLanguagePlanner
from mcp_hub.registry import PROJECT_ROOT, MCPRegistry, state_dir
from mcp_hub.results import ResultStore
from mcp_hub.router import CapabilityRouter
from mcp_hub.security import AuditLog, RateLimiter, redact_secrets
from mcp_hub.studios import integration_inventory, studio_status


class TaskAlreadyRunning(RuntimeError):
    """A paused task was already claimed by another resume request."""


class MCPHubService:
    def __init__(self, *, config_paths=None, state_path: Path | None = None,
                 auto_approve_write: bool = False, client_factory=None):
        base = Path(state_path) if state_path else state_dir()
        self.base_dir = base
        self.registry = MCPRegistry(config_paths=config_paths,
                                    state_path=base / "registry.json")
        self.discovery = DiscoveryService(self.registry)
        self.router = CapabilityRouter(self.registry)
        self.policy = PermissionPolicy(auto_approve_write=auto_approve_write)
        self.monitor = ExecutionMonitor()
        self.results = ResultStore(base / "results")
        self.audit = AuditLog(base / "audit.jsonl")
        self.orchestrator = WorkflowOrchestrator(
            self.registry, self.router, policy=self.policy,
            monitor=self.monitor, results=self.results, audit=self.audit,
            rate_limiter=RateLimiter(60, 60), client_factory=client_factory,
            artifact_roots=(Path.home(), PROJECT_ROOT),
        )
        self.planner = NaturalLanguagePlanner(self.router)
        self._pending: dict = {}
        self._lock = threading.RLock()

    # -- read-only views -------------------------------------------------
    def status(self) -> dict:
        servers = self.registry.public_servers()
        return {
            "servers": servers,
            "server_count": len(servers),
            "available": sum(1 for item in servers if item["status"] == "available"),
            "tool_count": len(self.registry.all_tools()),
            "capabilities": self.router.public_capabilities(),
            "studios": studio_status(self.registry),
            "integrations": integration_inventory(self.registry),
            "tasks": [task.public_dict() for task in self.monitor.list()[:10]],
            "history": self.results.history(limit=10),
        }

    def tools(self, query: str = "") -> list:
        if query:
            return [tool.public_dict() for tool in self.router.find_tools(query, limit=50)]
        return self.registry.public_tools()

    def task(self, task_id: str, *, events: bool = True) -> dict:
        return self.monitor.snapshot(task_id, events=events)

    def history(self, limit: int = 20) -> list:
        return self.results.history(limit=limit)

    def result(self, task_id: str):
        return self.results.get(task_id)

    # -- actions ---------------------------------------------------------
    def refresh(self, names=None) -> dict:
        report = self.discovery.refresh(names)
        return report.public_dict()

    def plan(self, request: str) -> dict:
        plan = self.planner.plan(request)
        matches = self.router.match(request)
        return {
            **plan.to_dict(),
            "matches": [match.public_dict() for match in matches],
            "capabilities": self.router.public_capabilities(),
        }

    def run(self, plan_data, approvals: dict | None = None,
            task_id: str | None = None) -> dict:
        plan = plan_data if isinstance(plan_data, ExecutionPlan) else ExecutionPlan.from_dict(plan_data)
        outcome = self.orchestrator.run(plan, approvals=approvals, task_id=task_id)
        with self._lock:
            if outcome["state"] == TaskState.WAITING_APPROVAL.value:
                self._pending[outcome["task_id"]] = {
                    "plan": plan,
                    "approvals": dict(approvals or {}),
                    "results": outcome["steps"],
                    "created_at": time.time(),
                }
            else:
                self._pending.pop(outcome["task_id"], None)
        return outcome

    def resume(self, task_id: str, approvals: dict) -> dict:
        with self._lock:
            pending = self._pending.get(task_id)
        if not pending:
            raise KeyError("no paused task with that id")
        merged = dict(pending["approvals"])
        merged.update(approvals or {})
        outcome = self.orchestrator.run(
            pending["plan"], approvals=merged, task_id=task_id,
            prior_results=pending["results"],
        )
        with self._lock:
            if outcome["state"] == TaskState.WAITING_APPROVAL.value:
                self._pending[task_id] = {
                    "plan": pending["plan"], "approvals": merged,
                    "results": outcome["steps"], "created_at": pending["created_at"],
                }
            else:
                self._pending.pop(task_id, None)
        return outcome

    # -- background execution (used by the web UI) -----------------------
    def start(self, plan_data, approvals: dict | None = None) -> dict:
        plan = plan_data if isinstance(plan_data, ExecutionPlan) else ExecutionPlan.from_dict(plan_data)
        plan.validate()
        task = self.monitor.create(plan.request, metadata={
            "plan_id": plan.id, "studio": plan.studio, "mode": "run",
        })
        self._spawn(task.id, plan, dict(approvals or {}), resume=False)
        return {"task_id": task.id, "state": "running", "plan_id": plan.id}

    def resume_async(self, task_id: str, approvals: dict) -> dict:
        with self._lock:
            pending = self._pending.get(task_id)
            if not pending:
                raise KeyError("no paused task with that id")
            if pending.get("claimed"):
                # Two resumes of the same plan would execute its steps twice.
                raise TaskAlreadyRunning("that task is already running")
            pending["claimed"] = True
            plan = pending["plan"]
        self._spawn(task_id, plan, dict(approvals or {}), resume=True)
        return {"task_id": task_id, "state": "running"}

    def _spawn(self, task_id, plan, approvals, *, resume):
        def work():
            try:
                if resume:
                    self.resume(task_id, approvals)
                else:
                    self.run(plan, approvals, task_id=task_id)
            except Exception as error:  # noqa: BLE001 - background work must record
                self.monitor.update(task_id, TaskState.FAILED)
                self.monitor.event(task_id, "error", redact_secrets(error))
                with self._lock:
                    # A failed resume must not stay claimed forever.
                    self._pending.pop(task_id, None)
        threading.Thread(target=work, name=f"mcp-task-{task_id}",
                         daemon=True).start()

    def cancel(self, task_id: str) -> dict:
        self.monitor.cancel(task_id)
        return self.monitor.snapshot(task_id, events=False)

    def call_tool(self, server: str, tool: str, arguments: dict | None = None,
                  approvals: dict | None = None) -> dict:
        plan = ExecutionPlan(
            request=f"Call {tool} on {server}",
            steps=[Step(id="call", server=server, tool=tool,
                        arguments=dict(arguments or {}))],
            studio="manual",
        )
        return self.orchestrator.run(plan, approvals=approvals)

    def pending_approvals(self) -> list:
        with self._lock:
            pending = list(self._pending.items())
        result = []
        for task_id, item in pending:
            requests = [
                value.get("approval_request")
                for value in item["results"].values()
                if value.get("status") == "waiting_approval" and value.get("approval_request")
            ]
            result.append({
                "task_id": task_id,
                "plan_id": item["plan"].id,
                "request": item["plan"].request,
                "created_at": item["created_at"],
                "approval_requests": requests,
            })
        return result


_HUB = None
_HUB_LOCK = threading.Lock()


def get_hub() -> MCPHubService:
    global _HUB
    with _HUB_LOCK:
        if _HUB is None:
            _HUB = MCPHubService()
        return _HUB


def reset_hub() -> None:
    """Test helper: drop the process-wide service."""
    global _HUB
    with _HUB_LOCK:
        _HUB = None
