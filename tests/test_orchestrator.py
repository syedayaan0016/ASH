"""Tests for multi-agent orchestration. No network, no real LLM calls."""
import json

import pytest

import automation.orchestrator as orch
from automation.agents import CODER, ROLES, role_messages
from automation.task_manager import list_tasks


def _planner(title, description=""):
    return [
        {"title": "Step one", "description": "first"},
        {"title": "Step two", "description": "second"},
    ]


def _drafter(step, provider):
    return f"def {step['title'].replace(' ', '_').lower()}():\n    return 1\n"


def _reviewer(step, code, provider):
    return {"approved": True, "notes": "ok"}


def test_role_messages_validation():
    assert ROLES["coder"] is CODER
    messages = role_messages(CODER, "write a function")
    assert messages[0]["role"] == "system"
    assert messages[1] == {"role": "user", "content": "write a function"}
    with pytest.raises(ValueError):
        role_messages(CODER, "  ")
    with pytest.raises(TypeError):
        role_messages("coder", "prompt")


def test_draft_steps_preserves_order_and_isolates_failures():
    steps = [{"title": f"s{i}", "description": ""} for i in range(4)]

    def flaky(step, provider):
        if step["title"] == "s2":
            raise RuntimeError("rate limited")
        return f"# {step['title']}\n"

    results = orch.draft_steps(steps, drafter=flaky, workers=3)
    assert [r["index"] for r in results] == [0, 1, 2, 3]
    assert results[2]["error"]
    assert results[0]["code"] == "# s0\n"
    assert all(r["code"] == "" for r in results if r["error"])


def test_draft_steps_default_worker_is_one(monkeypatch):
    monkeypatch.delenv("ASH_ORCHESTRATOR_WORKERS", raising=False)
    assert orch._workers_default() == 1
    monkeypatch.setenv("ASH_ORCHESTRATOR_WORKERS", "99")
    assert orch._workers_default() == orch.MAX_WORKERS
    monkeypatch.setenv("ASH_ORCHESTRATOR_WORKERS", "junk")
    assert orch._workers_default() == 1


def test_run_orchestration_awaits_approval_without_executing():
    report = orch.run_orchestration(
        "demo", "desc", planner=_planner, drafter=_drafter, reviewer=_reviewer,
        review=False, workers=2, max_steps=2,
    )
    assert report["executed"] is False
    assert report["status"] == "awaiting_approval"
    assert [s["status"] for s in report["steps"]] == ["awaiting_approval"] * 2
    for step in report["steps"]:
        assert step["task_id"]
        assert step["test"]["passed"] is True
        assert step["proposal"].startswith("automation/proposals/")

    tasks = list_tasks()
    assert len(tasks) == 2
    assert all(t["status"] == "awaiting_approval" for t in tasks)


def test_run_orchestration_blocks_on_syntax_error():
    def bad_drafter(step, provider):
        return "def broken(:\n    pass\n"

    report = orch.run_orchestration(
        "demo", planner=_planner, drafter=bad_drafter, max_steps=1,
    )
    assert report["status"] == "blocked"
    assert report["steps"][0]["status"] == "blocked"
    assert report["steps"][0]["test"]["passed"] is False
    assert list_tasks()[0]["status"] == "blocked"


def test_run_orchestration_review_rejection_blocks():
    report = orch.run_orchestration(
        "demo", planner=_planner, drafter=_drafter,
        reviewer=lambda step, code, provider: {"approved": False, "notes": "unsafe"},
        review=True, max_steps=1,
    )
    assert report["steps"][0]["status"] == "review_rejected"
    assert report["steps"][0]["review"]["notes"] == "unsafe"
    assert report["status"] == "blocked"


def test_run_orchestration_records_draft_failure():
    def failing(step, provider):
        raise RuntimeError("provider down")

    report = orch.run_orchestration(
        "demo", planner=_planner, drafter=failing, max_steps=1,
    )
    assert report["steps"][0]["status"] == "draft_failed"
    assert "provider down" in report["steps"][0]["error"]
    assert list_tasks() == []


def test_run_orchestration_caps_steps_and_falls_back_to_single_step():
    report = orch.run_orchestration(
        "demo", planner=lambda t, d: [], drafter=_drafter, max_steps=5,
    )
    assert len(report["steps"]) == 1
    assert report["steps"][0]["title"] == "demo"

    report = orch.run_orchestration(
        "demo", planner=lambda t, d: [{"title": f"s{i}"} for i in range(9)],
        drafter=_drafter, max_steps=3,
    )
    assert len(report["steps"]) == 3


def test_review_defaults_off(monkeypatch):
    monkeypatch.delenv("ASH_ORCHESTRATOR_REVIEW", raising=False)
    assert orch._review_enabled() is False
    monkeypatch.setenv("ASH_ORCHESTRATOR_REVIEW", "1")
    assert orch._review_enabled() is True
