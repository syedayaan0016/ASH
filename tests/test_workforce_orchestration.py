"""Tests for workforce orchestration. No network, no model calls."""
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from automation.workforce import orchestration as orch  # noqa: E402
from automation.workforce.registry import CONTEXT_KEYS, AgentRegistry  # noqa: E402


def _executor(recorder=None, fail_for=(), completed=None, barrier=None):
    """Build a fake executor: records calls, optionally fails for agent ids."""

    def run(subtask, context, agent, provider):
        if completed is not None:
            for dep in subtask.get("depends_on", []):
                assert dep in completed, f"{subtask['id']} ran before {dep}"
        if barrier is not None:
            barrier(subtask, agent)
        if agent.id in fail_for:
            raise RuntimeError(f"agent {agent.id} unavailable")
        if recorder is not None:
            recorder.append((subtask["id"], agent.id, tuple(sorted(context))))
        if completed is not None:
            completed.add(subtask["id"])
        return f"result of {subtask['id']} by {agent.id}"

    return run


# --- classification & decomposition -----------------------------------------

def test_classify_is_deterministic_and_capability_backed():
    caps = orch.classify_task("Fix the CSS bug in the frontend and add tests")
    assert {"css", "ui-implementation", "debugging", "testing"} <= set(caps)
    assert orch.classify_task("Fix the CSS bug in the frontend and add tests") == caps
    with pytest.raises(orch.PlanError):
        orch.classify_task("   ")


def test_classify_falls_back_to_a_real_capability():
    assert orch.classify_task("qwerty zxcv") == ("system-design",)


def test_decompose_shapes():
    with_desc = orch.decompose("t", "do the thing")
    assert [s["id"] for s in with_desc] == ["design", "implement", "verify"]
    assert with_desc[1]["depends_on"] == ["design"]
    assert with_desc[2]["depends_on"] == ["implement"]
    assert with_desc[2]["capabilities"] == ("testing", "regression")
    without = orch.decompose("t")
    assert len(without) == 1 and without[0]["id"] == "task"
    capped = orch.decompose("t", "desc", max_subtasks=2)
    assert len(capped) == 2
    with pytest.raises(orch.PlanError):
        orch.decompose("  ")


# --- conflict detection & ordering ------------------------------------------

def test_conflicts_duplicate_id_unknown_dep_self_dep_and_output():
    with pytest.raises(orch.PlanError, match="duplicate subtask id"):
        orch.detect_conflicts([{"id": "a"}, {"id": "a"}])
    with pytest.raises(orch.PlanError, match="unknown dependency"):
        orch.detect_conflicts([{"id": "a", "depends_on": ["ghost"]}])
    with pytest.raises(orch.PlanError, match="depends on itself"):
        orch.detect_conflicts([{"id": "a", "depends_on": ["a"]}])
    with pytest.raises(orch.PlanError, match="output conflict"):
        orch.detect_conflicts([
            {"id": "a", "output": "x.py"},
            {"id": "b", "output": "x.py"},
        ])


def test_cycle_detection_and_levels():
    with pytest.raises(orch.PlanError, match="cycle"):
        orch.detect_conflicts([
            {"id": "a", "depends_on": ["b"]},
            {"id": "b", "depends_on": ["a"]},
        ])
    levels = orch.detect_conflicts([
        {"id": "c", "depends_on": ["a", "b"]},
        {"id": "a"},
        {"id": "b"},
    ])
    assert levels == [["a", "b"], ["c"]]


# --- planning & selection ----------------------------------------------------

def test_build_plan_auto_selection_covers_capabilities():
    plan = orch.build_plan("Fix CSS bug", "fix frontend css and test it")
    assert plan["schema"] == 1 and plan["levels"]
    registry = AgentRegistry.load()
    for sub in plan["subtasks"]:
        agent = registry.get(sub["agent"])
        assert set(sub["capabilities"]) & set(agent.capabilities)
        assert sub["candidates"][0] == sub["agent"]
        assert sub["level"] >= 0


def test_build_plan_manual_selection_and_mismatch_warning():
    plan = orch.build_plan("t", "desc", agents={"verify": "software-architect"})
    by_id = {s["id"]: s for s in plan["subtasks"]}
    assert by_id["verify"]["agent"] == "software-architect"
    assert by_id["verify"]["candidates"] == ["software-architect"]
    assert any("shares no capability" in w for w in plan["warnings"])


def test_build_plan_rejects_unknown_manual_agent_or_subtask():
    with pytest.raises(orch.PlanError, match="unknown agent"):
        orch.build_plan("t", "desc", agents={"design": "ghost-agent"})
    with pytest.raises(orch.PlanError, match="unknown subtask"):
        orch.build_plan("t", "desc", agents={"ghost": "code-reviewer"})


def test_context_isolation_per_agent():
    registry = AgentRegistry.load()
    context = {key: f"value-{key}" for key in CONTEXT_KEYS}
    reviewer = registry.get("code-reviewer")
    scoped = orch.isolate_context(context, reviewer)
    assert set(scoped) == set(reviewer.context_scope)
    assert "git_state" not in scoped and "approved_decisions" not in scoped
    for spec in registry:
        assert set(orch.isolate_context(context, spec)) <= set(spec.context_scope)


# --- execution ----------------------------------------------------------------

def test_run_plan_is_dependency_aware_and_parallel_within_level(tmp_path):
    subtasks = [
        {"id": "a", "title": "a", "capabilities": ["python"], "depends_on": []},
        {"id": "b", "title": "b", "capabilities": ["css"], "depends_on": []},
        {"id": "c", "title": "c", "capabilities": ["testing"],
         "depends_on": ["a", "b"]},
    ]
    plan = orch.build_plan("t", subtasks=subtasks)
    assert plan["levels"] == [["a", "b"], ["c"]]
    completed = set()
    events = {"a": threading.Event(), "b": threading.Event()}

    def barrier(subtask, agent):
        # Each peer waits for the other to start: proves same-level parallelism.
        if subtask["id"] not in events:
            return
        events[subtask["id"]].set()
        peer = "b" if subtask["id"] == "a" else "a"
        assert events[peer].wait(timeout=5), "level did not run in parallel"

    executor = _executor(completed=completed, barrier=barrier)
    report = orch.run_plan(plan, executor=executor, workers=2,
                           history_dir=tmp_path)
    assert report["status"] == "ok"
    assert set(completed) == {"a", "b", "c"}
    assert report["results"]["c"]["status"] == "ok"


def test_run_plan_recovers_with_next_specialist(tmp_path):
    subtasks = [{"id": "check", "title": "check", "capabilities": ["review", "testing"],
                 "depends_on": []}]
    plan = orch.build_plan("t", subtasks=subtasks)
    candidates = plan["subtasks"][0]["candidates"]
    assert len(candidates) >= 2, "need two ranked specialists for recovery"
    calls = []
    executor = _executor(recorder=calls, fail_for={candidates[0]})
    report = orch.run_plan(plan, executor=executor, retries=1,
                           history_dir=tmp_path)
    assert report["status"] == "ok"
    record = report["results"]["check"]
    assert record["status"] == "ok"
    assert [a["agent"] for a in record["attempts"]] == [candidates[0]]
    assert record["agent"] == candidates[1]
    assert len(calls) == 1 and calls[0][1] == candidates[1]


def test_run_plan_failure_skips_dependents(tmp_path):
    subtasks = [
        {"id": "a", "title": "a", "capabilities": ["security"], "depends_on": []},
        {"id": "b", "title": "b", "capabilities": ["testing"], "depends_on": ["a"]},
    ]
    plan = orch.build_plan("t", subtasks=subtasks)
    only_agent = plan["subtasks"][0]["candidates"]
    executor = _executor(fail_for=set(only_agent))
    report = orch.run_plan(plan, executor=executor, retries=0,
                           history_dir=tmp_path)
    assert report["status"] == "failed"
    assert report["results"]["a"]["status"] == "failed"
    assert report["results"]["b"]["status"] == "skipped"
    assert report["results"]["b"]["reason"] == "dependency failed"
    assert report["auto_approved"] is False


def test_run_plan_clamps_workers_and_accepts_junk(tmp_path):
    subtasks = [
        {"id": "a", "title": "a", "capabilities": ["python"], "depends_on": []},
        {"id": "b", "title": "b", "capabilities": ["css"], "depends_on": []},
    ]
    plan = orch.build_plan("t", subtasks=subtasks)
    captured = {}
    real = orch.ThreadPoolExecutor

    class Spy(real):
        def __init__(self, max_workers=None, **kwargs):
            captured["max_workers"] = max_workers
            super().__init__(max_workers=max_workers, **kwargs)

    orch.ThreadPoolExecutor = Spy
    try:
        report = orch.run_plan(plan, executor=_executor(), workers=99,
                               history_dir=tmp_path)
    finally:
        orch.ThreadPoolExecutor = real
    assert report["status"] == "ok"
    assert captured["max_workers"] <= orch.MAX_LEVEL_WORKERS

    report = orch.run_plan(plan, executor=_executor(), workers="junk",
                           history_dir=tmp_path)
    assert report["status"] == "ok"


def test_run_plan_rejects_non_plan_input(tmp_path):
    with pytest.raises(orch.PlanError, match="schema-1"):
        orch.run_plan({"nope": True}, executor=_executor(),
                      history_dir=tmp_path)


# --- persistence, resume, observability ---------------------------------------

def test_history_persistence_and_resume_reruns_only_failures(tmp_path):
    subtasks = [
        {"id": "a", "title": "a", "capabilities": ["python"], "depends_on": []},
        {"id": "b", "title": "b", "capabilities": ["css"], "depends_on": ["a"]},
    ]
    plan = orch.build_plan("t", subtasks=subtasks)
    b_agent = plan["subtasks"][1]["candidates"]
    first = orch.run_plan(plan, executor=_executor(fail_for=set(b_agent)),
                          retries=0, history_dir=tmp_path)
    assert first["status"] == "failed"
    run_id = first["run_id"]
    stored = orch.load_run(run_id, tmp_path)
    assert stored["results"]["a"]["status"] == "ok"
    assert stored["results"]["b"]["status"] == "failed"

    calls = []
    second = orch.resume_run(run_id, history_dir=tmp_path,
                             executor=_executor(recorder=calls), retries=1)
    assert second["status"] == "ok"
    assert [c[0] for c in calls] == ["b"], "only the failed subtask re-ran"
    reloaded = orch.load_run(run_id, tmp_path)
    assert reloaded["results"]["b"]["status"] == "ok"
    assert len(reloaded["resumed"]) == 1

    runs = orch.list_runs(tmp_path)
    assert [r["run_id"] for r in runs] == [run_id]
    assert runs[0]["status"] == "ok"


def test_load_run_rejects_path_traversal(tmp_path):
    with pytest.raises(orch.PlanError, match="invalid run id"):
        orch.load_run("../escape", tmp_path)


def test_run_plan_rejects_run_id_path_escape(tmp_path):
    # H1 (SAGE): run_plan must validate a caller-supplied run_id the same
    # way load_run does; "../outside/pwned" previously wrote outside the
    # history directory.
    plan = orch.build_plan("t", subtasks=[
        {"id": "a", "title": "a", "capabilities": ["python"], "depends_on": []},
    ])
    history = tmp_path / "hist"
    for bad in ("../outside/pwned", "/tmp/abs-escape", "a/b", "..", 123):
        with pytest.raises(orch.PlanError, match="invalid run id"):
            orch.run_plan(plan, executor=_executor(), history_dir=history,
                          run_id=bad)
    assert not (tmp_path / "outside").exists()
    assert not history.exists() or list(history.glob("*.json")) == []


def test_summary_aggregates_in_dependency_order():
    plan = orch.build_plan("t", "desc")
    results = {
        sub["id"]: {"status": "ok", "agent": "x", "output": f"out-{sub['id']}"}
        for sub in plan["subtasks"]
    }
    summary = orch.aggregate_summary(plan, results)
    assert summary.index("design") < summary.index("implement") < summary.index("verify")
    assert "[ok]" in summary


def test_default_executor_routes_through_chat(monkeypatch):
    import automation.llm_providers as llm

    captured = {}

    def fake_chat(messages, provider=None):
        captured["messages"] = messages
        captured["provider"] = provider
        return "  reply text  "

    monkeypatch.setattr(llm, "chat", fake_chat)
    registry = AgentRegistry.load()
    agent = registry.get("code-reviewer")
    sub = {"id": "x", "title": "review this", "capabilities": ["review"]}
    out = orch.default_executor(sub, {"task": "ctx"}, agent, provider="groq")
    assert out == "reply text"
    assert captured["provider"] == "groq"
    assert captured["messages"][0]["role"] == "system"
    assert agent.name in captured["messages"][0]["content"]
    assert "review this" in captured["messages"][1]["content"]
    assert "task" in captured["messages"][1]["content"]
