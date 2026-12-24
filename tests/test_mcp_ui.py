"""Integration tests for the MCP endpoints of the ASH web UI."""
import json
import threading
import time

import pytest
from support_mcp import MockMCPServer

from ash_ui import server as srv


@pytest.fixture
def mock_mcp(tmp_path):
    server = MockMCPServer(tmp_path / "artifacts").start()
    yield server
    server.stop()


@pytest.fixture
def hub_env(tmp_path, monkeypatch, mock_mcp):
    config = tmp_path / "mcp.json"
    config.write_text(json.dumps({"servers": {
        "mock": {"transport": "http", "url": mock_mcp.url},
    }}))
    monkeypatch.setenv("ASH_MCP_CONFIG", str(config))
    monkeypatch.setenv("ASH_MCP_STATE_DIR", str(tmp_path / "state"))
    from mcp_hub import service
    service.reset_hub()
    yield
    service.reset_hub()


@pytest.fixture
def ui_server(hub_env):
    httpd = srv.create_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_port, httpd.ash_session_token
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=5)


def _get(port, token, path):
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        headers = {"X-ASH-Token": token} if token else {}
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        return response.status, json.loads(response.read().decode() or "{}")
    finally:
        conn.close()


def _post(port, token, path, payload):
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("POST", path, body=json.dumps(payload).encode(),
                     headers={"X-ASH-Token": token, "Content-Type": "application/json"})
        response = conn.getresponse()
        return response.status, json.loads(response.read().decode() or "{}")
    finally:
        conn.close()


def _wait(port, token, task_id, states, timeout=10.0):
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        status, last = _get(port, token, f"/api/mcp/task?id={task_id}")
        assert status == 200, last
        if last.get("state") in states:
            return last
        time.sleep(0.05)
    raise AssertionError(f"task did not reach {states}: {last}")


def test_mcp_endpoints_require_session(ui_server):
    port, _ = ui_server
    status, _payload = _get(port, "", "/api/mcp/status")
    assert status == 401


def test_status_plan_and_discovery(ui_server):
    port, token = ui_server
    status, payload = _get(port, token, "/api/mcp/status")
    assert status == 200
    assert "servers" in payload and "studios" in payload and "capabilities" in payload

    status, plan = _post(port, token, "/api/mcp/plan", {"request": "create a mystery video"})
    assert status == 200
    assert plan["studio"] == "creative"
    assert [step["id"] for step in plan["steps"]] == ["visuals", "clips", "edit"]

    status, bad = _post(port, token, "/api/mcp/plan", {"request": "x"})
    assert status == 400
    assert "error" in bad

    status, report = _post(port, token, "/api/mcp/discover", {"servers": ["mock"]})
    assert status == 200, report
    assert report["ok_count"] == 1

    status, tools = _get(port, token, "/api/mcp/tools?q=echo")
    assert status == 200
    assert any(tool["name"] == "read_echo" for tool in tools["tools"])


def test_run_and_poll_read_task(ui_server):
    port, token = ui_server
    _post(port, token, "/api/mcp/discover", {"servers": ["mock"]})
    plan = {"request": "status", "steps": [
        {"id": "a", "server": "mock", "tool": "read_status"},
    ]}
    status, started = _post(port, token, "/api/mcp/run", {"plan": plan})
    assert status == 202, started
    task = _wait(port, token, started["task_id"], {"completed", "failed", "partial"})
    assert task["state"] == "completed"


def _wait_approval(port, token, task_id, timeout=10.0):
    """Wait until the approvals view lists the task.

    The task state flips to waiting_approval just before the hub registers the
    pending entry, so an immediate read can legitimately be empty.
    """
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        status, last = _get(port, token, "/api/mcp/approvals")
        assert status == 200, last
        entry = next((item for item in last.get("pending", [])
                      if item["task_id"] == task_id), None)
        if entry and entry.get("approval_requests"):
            return entry
        time.sleep(0.05)
    raise AssertionError(f"task never appeared in approvals: {last}")


def test_write_waits_for_approval_then_resumes(ui_server):
    port, token = ui_server
    _post(port, token, "/api/mcp/discover", {"servers": ["mock"]})
    plan = {"request": "save", "steps": [
        {"id": "w", "server": "mock", "tool": "write_note", "arguments": {"text": "hello"}},
    ]}
    status, started = _post(port, token, "/api/mcp/run", {"plan": plan})
    assert status == 202
    task_id = started["task_id"]
    _wait(port, token, task_id, {"waiting_approval"})

    entry = _wait_approval(port, token, task_id)
    key = entry["approval_requests"][0]["key"]
    assert entry["approval_requests"][0]["permission"] == "write"

    status, resumed = _post(port, token, "/api/mcp/resume",
                            {"task_id": task_id, "approvals": {key: True}})
    assert status == 202, resumed
    task = _wait(port, token, task_id, {"completed", "failed"})
    assert task["state"] == "completed"

    status, history = _get(port, token, "/api/mcp/history")
    assert status == 200
    assert any(item["task_id"] == task_id for item in history["history"])
