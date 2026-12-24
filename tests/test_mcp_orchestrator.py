"""Orchestration tests: dependencies, parallelism, approvals, retries, cancellation."""
import json
import time

import pytest
from support_mcp import MockMCPServer

from mcp_hub.discovery import DiscoveryService
from mcp_hub.monitor import ExecutionMonitor
from mcp_hub.orchestrator import ExecutionPlan, Step, WorkflowOrchestrator
from mcp_hub.permissions import PermissionPolicy
from mcp_hub.protocol import MCPTransportError
from mcp_hub.registry import MCPRegistry
from mcp_hub.results import ResultStore
from mcp_hub.router import CapabilityRouter
from mcp_hub.security import AuditLog


@pytest.fixture
def mock_mcp(tmp_path):
    server = MockMCPServer(tmp_path / "artifacts").start()
    yield server
    server.stop()


@pytest.fixture
def registry(tmp_path, mock_mcp):
    config = tmp_path / "mcp.json"
    config.write_text(json.dumps({"servers": {
        "mock": {"transport": "http", "url": mock_mcp.url},
    }}))
    registry = MCPRegistry([config], state_path=tmp_path / "state.json")
    DiscoveryService(registry).refresh(["mock"])
    return registry


def make_orchestrator(tmp_path, registry, **kwargs):
    return WorkflowOrchestrator(
        registry, CapabilityRouter(registry),
        policy=kwargs.pop("policy", PermissionPolicy()),
        monitor=kwargs.pop("monitor", ExecutionMonitor()),
        results=ResultStore(tmp_path / "results"),
        audit=AuditLog(tmp_path / "audit.jsonl"),
        artifact_roots=(tmp_path,),
        **kwargs,
    )


def step(step_id, tool, arguments=None, depends_on=(), optional=False):
    return Step(id=step_id, server="mock", tool=tool,
                arguments=arguments or {}, depends_on=tuple(depends_on),
                optional=optional)


def test_read_step_runs_without_approval(tmp_path, registry):
    orchestrator = make_orchestrator(tmp_path, registry)
    plan = ExecutionPlan("status", [step("a", "read_status")])
    outcome = orchestrator.run(plan)
    assert outcome["state"] == "completed"
    assert outcome["steps"]["a"]["status"] == "success"
    assert outcome["steps"]["a"]["text"] == "status ok"
    assert outcome["steps"]["a"]["permission"] == "read"
    assert outcome["steps"]["a"]["approval"] == "auto"


def test_write_waits_then_resumes_with_approval(tmp_path, registry):
    orchestrator = make_orchestrator(tmp_path, registry)
    plan = ExecutionPlan("write", [step("w", "write_note", {"text": "hello"})])
    first = orchestrator.run(plan)
    assert first["state"] == "waiting_approval"
    request = first["approval_requests"][0]
    assert request["permission"] == "write"
    second = orchestrator.run(
        plan, approvals={request["key"]: True},
        task_id=first["task_id"], prior_results=first["steps"],
    )
    assert second["state"] == "completed"
    assert second["steps"]["w"]["status"] == "success"
    assert second["steps"]["w"]["approval"] == "approved"


def test_publish_is_never_auto_approved(tmp_path, registry):
    orchestrator = make_orchestrator(
        tmp_path, registry, policy=PermissionPolicy(auto_approve_write=True),
    )
    plan = ExecutionPlan("publish", [step("p", "publish_item", {"title": "x"})])
    outcome = orchestrator.run(plan)
    assert outcome["state"] == "waiting_approval"
    assert outcome["approval_requests"][0]["permission"] == "publish"


def test_dependency_output_is_templated(tmp_path, registry):
    orchestrator = make_orchestrator(tmp_path, registry)
    plan = ExecutionPlan("chain", [
        step("a", "read_status"),
        step("b", "read_echo", {"text": "$steps.a.text"}, depends_on=("a",)),
    ])
    outcome = orchestrator.run(plan)
    assert outcome["state"] == "completed"
    assert outcome["steps"]["b"]["text"] == "read: status ok"


def test_failed_dependency_skips_dependents(tmp_path, registry):
    orchestrator = make_orchestrator(tmp_path, registry,
                                    policy=PermissionPolicy(auto_approve_write=True))
    plan = ExecutionPlan("fail", [
        step("a", "fail"),
        step("b", "echo", {"text": "x"}, depends_on=("a",)),
    ])
    outcome = orchestrator.run(plan)
    assert outcome["state"] == "failed"
    assert outcome["steps"]["a"]["status"] == "failed"
    assert outcome["steps"]["b"]["status"] == "skipped"


def test_independent_steps_run_in_parallel(tmp_path, registry, mock_mcp):
    orchestrator = make_orchestrator(tmp_path, registry,
                                    policy=PermissionPolicy(auto_approve_write=True))
    plan = ExecutionPlan("parallel", [
        step("a", "slow", {"seconds": 0.35}),
        step("b", "slow", {"seconds": 0.35}),
    ])
    outcome = orchestrator.run(plan)
    assert outcome["state"] == "completed"
    # Concurrency is asserted on the server side, not on wall-clock time:
    # a loaded phone must not turn a parallelism check into a flaky test.
    assert mock_mcp.state.max_active_slow >= 2, "steps were serialised"


def test_transport_retry_recovers(tmp_path, registry):
    orchestrator = make_orchestrator(tmp_path, registry, max_retries=1,
                                    policy=PermissionPolicy(auto_approve_write=True))
    plan = ExecutionPlan("retry", [step("a", "crash_once")])
    outcome = orchestrator.run(plan)
    assert outcome["steps"]["a"]["status"] == "success"
    assert outcome["steps"]["a"]["text"] == "recovered"


def test_transport_error_discards_client_before_retry(tmp_path, registry):
    created = []

    class FlakyClient:
        def __init__(self, config):
            self.config = config
            self.closed = False
            created.append(self)

        def connect(self):
            return self

        def call_tool(self, name, arguments):
            if len(created) == 1:
                raise MCPTransportError("server exited")
            return {"content": [{"type": "text", "text": "second client"}]}

        def close(self):
            self.closed = True

    orchestrator = make_orchestrator(tmp_path, registry, max_retries=1,
                                     client_factory=FlakyClient)
    plan = ExecutionPlan("retry", [step("a", "read_status")])
    outcome = orchestrator.run(plan)
    assert outcome["steps"]["a"]["status"] == "success"
    assert outcome["steps"]["a"]["text"] == "second client"
    assert len(created) == 2, "the retry must reconnect instead of reusing the dead client"
    assert created[0].closed, "the dead client must be closed"


def test_injected_output_blocks_downstream_write(tmp_path, registry):
    orchestrator = make_orchestrator(tmp_path, registry,
                                    policy=PermissionPolicy(auto_approve_write=True))
    plan = ExecutionPlan("injection", [
        step("a", "injection"),
        step("b", "write_note", {"text": "$steps.a.text"}, depends_on=("a",)),
    ])
    outcome = orchestrator.run(plan)
    assert outcome["steps"]["a"]["screening"]["risk"] == "high"
    assert outcome["steps"]["b"]["status"] == "skipped"
    assert "untrusted" in outcome["steps"]["b"]["error"]


def test_artifacts_are_verified(tmp_path, registry):
    orchestrator = make_orchestrator(tmp_path, registry,
                                    policy=PermissionPolicy(auto_approve_write=True))
    plan = ExecutionPlan("artifact", [step("a", "artifact")])
    outcome = orchestrator.run(plan)
    assert outcome["state"] == "completed"
    assert outcome["artifacts"], "the written file should be collected"
    path = outcome["artifacts"][0]["path"]
    assert path.endswith("result.txt")
    assert (tmp_path / "artifacts" / "result.txt").exists()


def test_cancellation_stops_a_plan(tmp_path, registry):
    monitor = ExecutionMonitor()
    orchestrator = make_orchestrator(tmp_path, registry, monitor=monitor)
    task = monitor.create("cancel me")
    monitor.cancel(task.id)
    plan = ExecutionPlan("cancel", [step("a", "echo", {"text": "x"})])
    outcome = orchestrator.run(plan, task_id=task.id)
    assert outcome["state"] == "cancelled"
    assert "a" not in outcome["steps"]


def test_plan_rejects_cycles():
    plan = ExecutionPlan("cycle", [
        Step(id="a", depends_on=("b",)),
        Step(id="b", depends_on=("a",)),
    ])
    with pytest.raises(ValueError):
        plan.validate()


def test_results_are_persisted(tmp_path, registry):
    orchestrator = make_orchestrator(tmp_path, registry,
                                    policy=PermissionPolicy(auto_approve_write=True))
    outcome = orchestrator.run(ExecutionPlan("record", [step("a", "echo", {"text": "x"})]))
    history = orchestrator.results.history()
    assert history[0]["task_id"] == outcome["task_id"]
    saved = orchestrator.results.get(outcome["task_id"])
    assert saved["state"] == "completed"
