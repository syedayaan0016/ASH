"""Dependency-aware MCP workflow orchestration.

A plan is a list of steps. Independent steps in the same dependency layer run
concurrently; every step passes through argument validation, permission
checks, rate limiting, bounded retries, output screening and artifact
verification before its result is recorded.
"""
from __future__ import annotations

import contextlib
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from mcp_hub.client import MCPClient
from mcp_hub.monitor import ExecutionMonitor, TaskState
from mcp_hub.permissions import (
    ApprovalRequest,
    ApprovalRequired,
    PermissionDenied,
    PermissionLevel,
    PermissionPolicy,
    classify_tool,
)
from mcp_hub.protocol import MCPError, MCPTransportError
from mcp_hub.registry import MCPRegistry
from mcp_hub.results import (
    Artifact,
    ResultStore,
    TaskResult,
    extract_artifacts,
    tool_text,
)
from mcp_hub.router import CapabilityRouter
from mcp_hub.security import (
    ArgumentValidationError,
    AuditLog,
    RateLimiter,
    redact_secrets,
    screen_untrusted,
    validate_arguments,
)

STEP_STATUSES = ("success", "failed", "skipped", "cancelled", "waiting_approval")


@dataclass
class Step:
    id: str
    capability: str = ""
    tool: str = ""
    server: str = ""
    arguments: dict = field(default_factory=dict)
    depends_on: tuple = ()
    description: str = ""
    optional: bool = False
    permission: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id, "capability": self.capability, "tool": self.tool,
            "server": self.server, "arguments": self.arguments,
            "depends_on": list(self.depends_on), "description": self.description,
            "optional": self.optional, "permission": self.permission,
        }

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or not data.get("id"):
            raise ValueError("a step needs an id")
        return cls(
            id=str(data["id"]), capability=str(data.get("capability", "")),
            tool=str(data.get("tool", "")), server=str(data.get("server", "")),
            arguments=dict(data.get("arguments") or {}),
            depends_on=tuple(str(item) for item in data.get("depends_on") or ()),
            description=str(data.get("description", ""))[:500],
            optional=bool(data.get("optional", False)),
            permission=str(data.get("permission", "")),
        )


@dataclass
class ExecutionPlan:
    request: str
    steps: list
    studio: str = ""
    notes: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    id: str = field(default_factory=lambda: f"plan-{uuid.uuid4().hex[:10]}")
    created_at: float = field(default_factory=time.time)

    def validate(self) -> None:
        ids = [step.id for step in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate step ids in plan")
        known = set(ids)
        for step in self.steps:
            unknown = set(step.depends_on) - known
            if unknown:
                raise ValueError(f"step {step.id!r} depends on unknown steps {sorted(unknown)}")
            if step.id in step.depends_on:
                raise ValueError(f"step {step.id!r} depends on itself")
        self.layers()  # raises on cycles

    def layers(self) -> list:
        pending = {step.id: set(step.depends_on) for step in self.steps}
        by_id = {step.id: step for step in self.steps}
        layers = []
        while pending:
            ready = sorted(step_id for step_id, deps in pending.items() if not deps)
            if not ready:
                raise ValueError("plan has a dependency cycle")
            layers.append([by_id[step_id] for step_id in ready])
            for step_id in ready:
                pending.pop(step_id)
            for deps in pending.values():
                deps -= set(ready)
        return layers

    def to_dict(self) -> dict:
        return {
            "id": self.id, "request": self.request, "studio": self.studio,
            "notes": self.notes, "missing": self.missing,
            "steps": [step.to_dict() for step in self.steps],
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            request=str(data.get("request", "")),
            steps=[Step.from_dict(item) for item in data.get("steps", [])],
            studio=str(data.get("studio", "")),
            notes=list(data.get("notes") or []),
            missing=list(data.get("missing") or []),
            id=str(data.get("id") or f"plan-{uuid.uuid4().hex[:10]}"),
        )


class _ClientPool:
    """One client per server for the duration of a run, closed at the end."""

    def __init__(self, registry: MCPRegistry, factory=None):
        self.registry = registry
        self.factory = factory or MCPClient
        self._clients: dict = {}
        self._lock = threading.Lock()

    def get(self, name: str):
        with self._lock:
            if name not in self._clients:
                client = self.factory(self.registry.get(name))
                client.connect()
                self._clients[name] = client
            return self._clients[name]

    def discard(self, name: str) -> None:
        """Forget a failed client so the next attempt reconnects."""
        with self._lock:
            client = self._clients.pop(name, None)
        if client is not None:
            with contextlib.suppress(Exception):
                client.close()

    def close(self) -> None:
        with self._lock:
            clients, self._clients = self._clients, {}
        for client in clients.values():
            with contextlib.suppress(Exception):  # closing must never mask a result
                client.close()


def _lookup(value, path: list):
    for part in path:
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            raise KeyError(f"template path not found: {'.'.join(path)}")
    return value


class WorkflowOrchestrator:
    def __init__(self, registry: MCPRegistry, router: CapabilityRouter, *,
                 policy: PermissionPolicy | None = None,
                 monitor: ExecutionMonitor | None = None,
                 results: ResultStore | None = None,
                 audit: AuditLog | None = None,
                 rate_limiter: RateLimiter | None = None,
                 max_workers: int = 4, max_retries: int = 1,
                 client_factory=None, artifact_roots=()):
        self.registry = registry
        self.router = router
        self.policy = policy or PermissionPolicy()
        self.monitor = monitor or ExecutionMonitor()
        self.results = results
        self.audit = audit
        self.rate_limiter = rate_limiter or RateLimiter(60, 60)
        self.max_workers = max(1, min(int(max_workers), 8))
        self.max_retries = max(0, min(int(max_retries), 3))
        self.client_factory = client_factory
        self.artifact_roots = tuple(artifact_roots)

    # -- helpers ---------------------------------------------------------
    def _audit(self, event, **details):
        if self.audit is not None:
            try:
                self.audit.record(event, **details)
            except OSError:
                pass

    def _render_arguments(self, arguments, step_results):
        """Replace ``$steps.<id>.text`` / ``.structured.<key>`` references."""
        def render(value):
            if isinstance(value, str) and value.startswith("$steps."):
                parts = value.split(".")
                source = step_results.get(parts[1])
                if not source or source.get("status") != "success":
                    raise ValueError(f"template source {parts[1]!r} did not succeed")
                if len(parts) >= 3 and parts[2] == "text":
                    return source.get("text", "")
                if len(parts) >= 3 and parts[2] == "structured":
                    return _lookup(source.get("structured"), parts[3:])
                raise ValueError("unsupported template reference")
            if isinstance(value, dict):
                return {key: render(item) for key, item in value.items()}
            if isinstance(value, list):
                return [render(item) for item in value]
            return value
        return render(arguments)

    def _resolve_tool(self, step: Step):
        if step.server and step.tool:
            record = self.registry.get_tool(step.server, step.tool)
            if record is None:
                raise KeyError(f"tool {step.tool!r} is not discovered on {step.server!r}")
            return record
        if step.tool:
            for record in self.registry.all_tools():
                if record.name == step.tool:
                    return record
            raise KeyError(f"tool {step.tool!r} is not discovered")
        query = step.capability or step.description
        record = self.router.best_tool(query) if query else None
        if record is None:
            raise KeyError("no available tool matches this step")
        return record

    def _dependencies_ok(self, step: Step, step_results: dict) -> tuple:
        for dependency in step.depends_on:
            result = step_results.get(dependency)
            if not result or result.get("status") != "success":
                return False, f"dependency {dependency!r} did not succeed"
        return True, ""

    def _wait_cancel(self, task_id: str) -> bool:
        return self.monitor.is_cancelled(task_id)

    # -- one step --------------------------------------------------------
    def _run_step(self, step: Step, plan: ExecutionPlan, task_id: str,
                  approvals: dict, step_results: dict, pool: _ClientPool) -> dict:
        started = time.monotonic()
        result = {
            "id": step.id, "status": "failed", "server": "", "tool": "",
            "permission": "", "approval": "", "duration_ms": 0,
            "text": "", "structured": None, "screening": {}, "artifacts": [],
            "error": "", "description": step.description,
        }
        if self._wait_cancel(task_id):
            result["status"] = "cancelled"
            return result
        ok, reason = self._dependencies_ok(step, step_results)
        if not ok:
            result.update(status="skipped", error=reason)
            self.monitor.event(task_id, "step_skipped", reason, step_id=step.id)
            return result
        try:
            record = self._resolve_tool(step)
        except KeyError as error:
            result["error"] = str(error)
            self.monitor.event(task_id, "step_failed", str(error), step_id=step.id)
            return result
        config = self.registry.get(record.server)
        result.update(server=record.server, tool=record.name)
        try:
            arguments = self._render_arguments(step.arguments, step_results)
            validate_arguments(record.input_schema, arguments)
        except (ValueError, KeyError, ArgumentValidationError) as error:
            result["error"] = redact_secrets(error)
            self.monitor.event(task_id, "step_failed", result["error"], step_id=step.id)
            return result

        level = classify_tool(
            record.name, record.description,
            overrides=config.permissions,
            capability_permission=step.permission or None,
        )
        result["permission"] = level.value
        request = ApprovalRequest(
            task_id=task_id, step_id=step.id, server=record.server,
            tool=record.name, permission=level,
            reason=step.description or f"{record.server}:{record.name}",
            arguments=arguments,
        )
        try:
            result["approval"] = self.policy.check(request, approvals)
        except ApprovalRequired:
            result["status"] = "waiting_approval"
            result["approval_request"] = request.public_dict()
            self.monitor.event(task_id, "approval_required",
                               f"{level.value} approval needed for {record.name}",
                               step_id=step.id)
            return result
        except PermissionDenied as error:
            result["error"] = str(error)
            self._audit("mcp.permission_denied", task=task_id, step=step.id,
                        server=record.server, tool=record.name, permission=level.value)
            self.monitor.event(task_id, "permission_denied", str(error), step_id=step.id)
            return result

        if not self.rate_limiter.allow(record.server):
            result["error"] = "rate limit reached for this server"
            self.monitor.event(task_id, "rate_limited", result["error"], step_id=step.id)
            return result

        # Do not feed a high-risk upstream output into a non-read action.
        for dependency in step.depends_on:
            upstream = step_results.get(dependency) or {}
            if (upstream.get("screening") or {}).get("risk") == "high" and level is not PermissionLevel.READ:
                result.update(status="skipped",
                              error="upstream output flagged as untrusted")
                self.monitor.event(task_id, "step_skipped", result["error"], step_id=step.id)
                return result

        self.monitor.event(task_id, "tool_call", f"calling {record.server}:{record.name}",
                           step_id=step.id, permission=level.value)
        attempt = 0
        while True:
            attempt += 1
            try:
                client = pool.get(record.server)
                raw = client.call_tool(record.name, arguments)
                break
            except MCPTransportError as error:
                # A cached client that failed the transport is dead (the
                # server exited or the connection broke): retrying through it
                # could never succeed. Drop it so the retry reconnects.
                pool.discard(record.server)
                if attempt > self.max_retries or self._wait_cancel(task_id):
                    result["error"] = redact_secrets(error)
                    self._audit("mcp.tool_failed", task=task_id, step=step.id,
                                server=record.server, tool=record.name,
                                permission=level.value, attempts=attempt)
                    self.monitor.event(task_id, "step_failed", result["error"], step_id=step.id)
                    result["duration_ms"] = int((time.monotonic() - started) * 1000)
                    return result
                self.monitor.event(task_id, "retry",
                                   f"transport error, retry {attempt}/{self.max_retries}",
                                   step_id=step.id)
                time.sleep(min(0.2 * attempt, 1.0))
            except (MCPError, OSError, ValueError) as error:
                result["error"] = redact_secrets(error)
                self._audit("mcp.tool_failed", task=task_id, step=step.id,
                            server=record.server, tool=record.name,
                            permission=level.value, attempts=attempt)
                self.monitor.event(task_id, "step_failed", result["error"], step_id=step.id)
                result["duration_ms"] = int((time.monotonic() - started) * 1000)
                return result

        text = tool_text(raw)
        screening = screen_untrusted(text)
        artifacts = extract_artifacts(raw, server=record.server, tool=record.name,
                                      allowed_roots=self.artifact_roots)
        result.update(
            status="success", text=screening.text, structured=raw.get("structuredContent"),
            screening={"risk": screening.risk, "findings": list(screening.findings)},
            artifacts=[artifact.public_dict() for artifact in artifacts],
        )
        self._audit("mcp.tool_success", task=task_id, step=step.id,
                    server=record.server, tool=record.name,
                    permission=level.value, approval=result["approval"],
                    screening=screening.risk, artifacts=len(artifacts))
        self.monitor.event(task_id, "step_success", f"{record.name} finished",
                           step_id=step.id, screening=screening.risk,
                           artifacts=len(artifacts))
        result["duration_ms"] = int((time.monotonic() - started) * 1000)
        return result

    # -- whole plan ------------------------------------------------------
    def run(self, plan: ExecutionPlan, *, approvals: dict | None = None,
            task_id: str | None = None, prior_results: dict | None = None) -> dict:
        plan.validate()
        approvals = approvals or {}
        step_results = dict(prior_results or {})
        if task_id is None:
            task_id = self.monitor.create(plan.request, metadata={
                "plan_id": plan.id, "studio": plan.studio}).id
        else:
            self.monitor.get(task_id)
        self.monitor.update(task_id, TaskState.RUNNING)
        self.monitor.event(task_id, "plan_start", f"{len(plan.steps)} steps")
        pool = _ClientPool(self.registry, self.client_factory)
        artifacts = []
        for step_result in step_results.values():
            for item in step_result.get("artifacts") or []:
                artifacts.append(Artifact(**item))
        try:
            for layer in plan.layers():
                pending = [step for step in layer
                           if step.id not in step_results
                           or step_results[step.id].get("status") == "waiting_approval"]
                if not pending:
                    continue
                if self._wait_cancel(task_id):
                    break
                with ThreadPoolExecutor(max_workers=min(self.max_workers, len(pending))) as executor:
                    futures = {
                        step.id: executor.submit(
                            self._run_step, step, plan, task_id, approvals,
                            step_results, pool,
                        )
                        for step in pending
                    }
                    for step_id, future in futures.items():
                        try:
                            step_results[step_id] = future.result()
                        except Exception as error:  # noqa: BLE001 - never lose the task
                            step_results[step_id] = {
                                "id": step_id, "status": "failed",
                                "error": redact_secrets(error), "artifacts": [],
                                "screening": {}, "permission": "", "duration_ms": 0,
                            }
                        for item in step_results[step_id].get("artifacts") or []:
                            artifacts.append(Artifact(**item))
                if any(result.get("status") == "waiting_approval"
                       for result in step_results.values()):
                    break
        finally:
            pool.close()

        cancelled = self._wait_cancel(task_id)
        waiting = [result for result in step_results.values()
                   if result.get("status") == "waiting_approval"]
        required = [step for step in plan.steps if not step.optional]
        failed_required = [
            step.id for step in required
            if step_results.get(step.id, {}).get("status") in {"failed", "skipped", "cancelled"}
        ]
        optional_failed = [
            step.id for step in plan.steps if step.optional
            and step_results.get(step.id, {}).get("status") in {"failed", "skipped"}
        ]
        missing_steps = [step.id for step in plan.steps if step.id not in step_results]
        if cancelled:
            state = TaskState.CANCELLED
        elif waiting:
            state = TaskState.WAITING_APPROVAL
        elif failed_required or missing_steps:
            state = TaskState.FAILED
        elif optional_failed:
            state = TaskState.PARTIAL
        else:
            state = TaskState.COMPLETED
        self.monitor.update(task_id, state)
        self.monitor.event(task_id, "plan_end", state.value)
        outcome = {
            "task_id": task_id,
            "plan_id": plan.id,
            "request": plan.request,
            "studio": plan.studio,
            "state": state.value,
            "steps": step_results,
            "order": [step.id for step in plan.steps],
            "approval_requests": [result.get("approval_request")
                                  for result in step_results.values()
                                  if result.get("status") == "waiting_approval"],
            "artifacts": [artifact.public_dict() for artifact in artifacts],
            "finished_at": time.time(),
        }
        if self.results is not None:
            task_result = TaskResult(
                task_id=task_id, request=plan.request, state=state.value,
                steps=[{"id": key, "status": value.get("status"),
                        "server": value.get("server"), "tool": value.get("tool"),
                        "permission": value.get("permission"),
                        "duration_ms": value.get("duration_ms"),
                        "error": value.get("error", "")}
                       for key, value in step_results.items()],
                artifacts=artifacts, finished_at=outcome["finished_at"],
            )
            try:
                self.results.save(task_result, raw_steps=step_results)
            except OSError:
                pass
        self._audit("mcp.plan_finished", task=task_id, plan=plan.id, state=state.value)
        return outcome
