"""Tests for automation.background_dev orchestration."""
import os
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import automation.background_dev as bd


def test_run_development_sanitizes_step_error(tmp_path):
    # Isolate job file
    job_file = tmp_path / "dev_jobs.json"
    bd.JOB_FILE = job_file

    with patch("automation.background_dev.plan_task", return_value=[{"title": "s", "description": "d"}]):
        with patch("automation.background_dev.llm_chat", side_effect=Exception("secret gsk_abc123")):
            with patch("automation.background_dev.add_task", return_value={"id": "t1"}):
                with patch("automation.background_dev.update_task", return_value={"id": "t1"}):
                    job = bd.run_development("task", "desc", auto_approve=True)
    assert job["status"] in ("failed", "completed", "awaiting_approval", "blocked")
    # ensure no secret leaked in any step error
    for step in job["steps"]:
        if step.get("error"):
            assert "gsk_abc123" not in step["error"]


def test_job_status_awaiting_approval_not_completed(tmp_path):
    job_file = tmp_path / "dev_jobs2.json"
    bd.JOB_FILE = job_file

    with patch("automation.background_dev.plan_task", return_value=[{"title": "s", "description": "d"}]):
        with patch("automation.background_dev.llm_chat", return_value="def x(): pass"):
            with patch("automation.background_dev.normalize_code", return_value="def x(): pass"):
                with patch("automation.background_dev.create_proposal", return_value={"path": "automation/proposals/x.py"}):
                    with patch("automation.background_dev.test_python_file", return_value={"passed": True, "error": None}):
                        with patch("automation.background_dev.add_task", return_value={"id": "t1"}):
                            with patch("automation.background_dev.update_task", return_value={"id": "t1"}):
                                with patch("automation.background_dev.decide_proposal", side_effect=Exception("nope")):
                                    job = bd.run_development("task", "desc", auto_approve=True)
    # step should be awaiting_approval because approval failed
    assert any(s.get("status") == "awaiting_approval" for s in job["steps"])

def test_start_development_reuses_running_job(tmp_path):
    import threading
    import time
    from unittest.mock import patch

    job_file = tmp_path / "jobs_dup.json"
    bd.JOB_FILE = job_file

    started = threading.Event()
    release = threading.Event()

    def slow_plan(*args, **kwargs):
        started.set()
        release.wait(timeout=5)
        return [{"title": "s", "description": "d"}]

    with patch("automation.background_dev.plan_task", side_effect=slow_plan):
        with patch("automation.background_dev.llm_chat", return_value="def x(): pass"):
            with patch("automation.background_dev.normalize_code", return_value="def x(): pass"):
                with patch("automation.background_dev.create_proposal", return_value={"path": "automation/proposals/x.py"}):
                    with patch("automation.background_dev.test_python_file", return_value={"passed": True, "error": None}):
                        with patch("automation.background_dev.add_task", return_value={"id": "t1"}):
                            with patch("automation.background_dev.update_task", return_value={"id": "t1"}):
                                first = bd.start_development("duplicate-title", "desc")
                                assert started.wait(timeout=5)
                                second = bd.start_development("duplicate-title", "desc")
                                assert first == second
                                release.set()
                                # Wait for the background worker to finish before
                                # restoring or replacing shared test state.
                                assert bd.shutdown_workers(timeout_seconds=5) == 0


def test_start_development_allows_new_job_after_completion(tmp_path):
    from unittest.mock import patch

    job_file = tmp_path / "jobs_done.json"
    bd.JOB_FILE = job_file

    with patch("automation.background_dev.plan_task", return_value=[]):
        with patch("automation.background_dev.add_task", return_value={"id": "t1"}):
            with patch("automation.background_dev.update_task", return_value={"id": "t1"}):
                first_job = bd.run_development("completed-title", "desc")
                second_id = bd.start_development("completed-title", "desc")
                assert second_id != first_job["id"]
                assert bd.shutdown_workers(timeout_seconds=5) == 0


def test_concurrent_job_updates_no_corruption(tmp_path):
    bd.JOB_FILE = tmp_path / "jobs_concurrent.json"

    def worker(index):
        bd._set_job(f"j{index}", status="done", index=index)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    jobs = bd.list_jobs()
    assert len(jobs) == 20
    assert all(job["status"] == "done" for job in jobs.values())


def test_empty_plan_keeps_task_and_job_consistent(tmp_path):
    job_file = tmp_path / "empty_plan.json"
    bd.JOB_FILE = job_file
    updates = []

    def record_update(task_id, status, **kwargs):
        updates.append((task_id, status))
        return {"id": task_id}

    with patch("automation.background_dev.plan_task", return_value=[]):
        with patch("automation.background_dev.add_task", return_value={"id": "empty-task"}):
            with patch("automation.background_dev.update_task", side_effect=record_update):
                job = bd.run_development("empty-plan", "desc", job_file=job_file)

    assert job["status"] == "completed"
    assert job["steps"] == []
    assert ("empty-task", "in_progress") in updates
    assert ("empty-task", "completed") in updates
    assert ("empty-task", "blocked") not in updates


def test_invalid_plan_marks_job_failed_and_task_blocked(tmp_path):
    job_file = tmp_path / "invalid_plan.json"
    bd.JOB_FILE = job_file
    updates = []

    def record_update(task_id, status, **kwargs):
        updates.append((task_id, status))
        return {"id": task_id}

    with patch("automation.background_dev.plan_task", return_value=None):
        with patch("automation.background_dev.add_task", return_value={"id": "bad-task"}):
            with patch("automation.background_dev.update_task", side_effect=record_update):
                job = bd.run_development("invalid-plan", "desc", job_file=job_file)

    assert job["status"] == "failed"
    assert ("bad-task", "blocked") in updates
    assert ("bad-task", "completed") not in updates


def test_heartbeat_during_long_step(monkeypatch):
    calls = []
    monkeypatch.setattr(bd, "heartbeat_task", lambda task_id: calls.append(task_id))

    with bd._heartbeat_during("task-1", interval=0.01):
        time.sleep(0.06)

    assert len(calls) >= 2
    assert all(task_id == "task-1" for task_id in calls)


def test_desired_status_report_detects_job_divergence(tmp_path):
    job_file = tmp_path / "dev_jobs_divergence.json"
    bd.JOB_FILE = job_file
    bd._save_jobs({
        "job-div": {
            "id": "job-div",
            "title": "t",
            "status": "running",
            "desired_status": "completed",
        }
    }, job_file=job_file)

    assert bd.desired_status_report(job_file=job_file) == [{
        "id": "job-div", "actual": "running", "desired": "completed"
    }]


def test_start_development_recovers_verified_dead_owner(tmp_path):
    """Verified-dead owner (PID reused / dead process identity) is recoverable."""
    job_file = tmp_path / "jobs_orphan.json"
    bd.JOB_FILE = job_file

    stale_id = "deadbeef"
    bd._save_jobs({
        stale_id: {
            "id": stale_id,
            "title": "orphan-title",
            "description": "desc",
            "status": "running",
            "started_at": "2000-01-01T00:00:00+00:00",
            "updated_at": "2000-01-01T00:00:00+00:00",
            "owner": {
                "pid": 99999999,
                "proc_start": "1",
                "nonce": "oldnonce",
            },
        }
    }, job_file=job_file)

    with patch("automation.background_dev.plan_task", return_value=[]):
        with patch("automation.background_dev.add_task", return_value={"id": "t-orphan"}):
            with patch("automation.background_dev.update_task", return_value={"id": "t-orphan"}):
                new_id = bd.start_development("orphan-title", "desc", job_file=job_file)
                assert new_id != stale_id
                assert bd.shutdown_workers(timeout_seconds=5) == 0

    jobs = bd._load_jobs(job_file)
    assert jobs[stale_id]["status"] == "failed"
    assert "orphaned" in jobs[stale_id].get("error", "")
    assert "owner process identity verified dead" in jobs[stale_id]["recovery"]["reason"]
    assert jobs[stale_id]["recovery"]["state"] == "completed"
    assert jobs[new_id]["title"] == "orphan-title"
    assert jobs[new_id]["owner"]["pid"] == os.getpid()
    assert jobs[new_id]["owner"]["nonce"]


def test_start_development_rejects_legacy_unknown_owner(tmp_path):
    """Legacy/unknown ownership must not be auto-recovered by timestamp alone."""
    job_file = tmp_path / "jobs_legacy.json"
    bd.JOB_FILE = job_file

    stale_id = "legacy1"
    bd._save_jobs({
        stale_id: {
            "id": stale_id,
            "title": "legacy-title",
            "description": "desc",
            "status": "running",
            "started_at": "2000-01-01T00:00:00+00:00",
            "updated_at": "2000-01-01T00:00:00+00:00",
            # no owner metadata (legacy)
        }
    }, job_file=job_file)

    try:
        bd.start_development("legacy-title", "desc", job_file=job_file)
        assert False, "expected RuntimeError"
    except RuntimeError as e:
        assert "unknown ownership" in str(e)

    jobs = bd._load_jobs(job_file)
    assert jobs[stale_id]["status"] == "running"  # unchanged


def test_recover_orphaned_job_requires_exact_task_linkage(tmp_path):
    job_file = tmp_path / "jobs_recover.json"
    task_file = tmp_path / "tasks.json"
    bd.JOB_FILE = job_file

    job_id = "job1"
    owner = {"pid": 99999999, "proc_start": "1", "nonce": "nonce1"}
    bd._save_jobs({
        job_id: {
            "id": job_id,
            "title": "t",
            "status": "running",
            "task_id": "task1",
            "owner": owner,
            "started_at": "2000-01-01T00:00:00+00:00",
            "updated_at": "2000-01-01T00:00:00+00:00",
        }
    }, job_file=job_file)
    task_file.write_text(__import__("json").dumps([{
        "id": "task1", "status": "in_progress", "active_job_id": "other-job", "active_owner_nonce": "nonce1",
        "created_at": "2000-01-01T00:00:00+00:00", "updated_at": "2000-01-01T00:00:00+00:00"
    }]), encoding="utf-8")

    result = bd.recover_orphaned_job(job_id, job_file=job_file, task_path=task_file)
    assert result["status"] == "recovered"
    assert result["task"]["status"] == "skipped_linkage_mismatch"
    tasks = __import__("json").loads(task_file.read_text(encoding="utf-8"))
    assert tasks[0]["status"] == "in_progress"  # not mutated


def test_recover_orphaned_job_reconciles_exact_linkage_and_is_idempotent(tmp_path):
    job_file = tmp_path / "jobs_recover2.json"
    task_file = tmp_path / "tasks.json"
    bd.JOB_FILE = job_file

    job_id = "job2"
    owner = {"pid": 99999999, "proc_start": "1", "nonce": "nonce2"}
    bd._save_jobs({
        job_id: {
            "id": job_id,
            "title": "t",
            "status": "running",
            "task_id": "task2",
            "owner": owner,
            "started_at": "2000-01-01T00:00:00+00:00",
            "updated_at": "2000-01-01T00:00:00+00:00",
        }
    }, job_file=job_file)
    task_file.write_text(__import__("json").dumps([{
        "id": "task2", "status": "in_progress", "active_job_id": "job2", "active_owner_nonce": "nonce2",
        "created_at": "2000-01-01T00:00:00+00:00", "updated_at": "2000-01-01T00:00:00+00:00"
    }]), encoding="utf-8")

    result = bd.recover_orphaned_job(job_id, job_file=job_file, task_path=task_file)
    assert result["status"] == "recovered"
    assert result["task"]["status"] == "reconciled"
    tasks = __import__("json").loads(task_file.read_text(encoding="utf-8"))
    assert tasks[0]["status"] == "blocked"
    assert tasks[0]["active_job_id"] == "job2"
    assert "owner process identity verified dead" in tasks[0]["recovery_reason"]
    assert tasks[0]["recovery_id"]

    # idempotent
    result2 = bd.recover_orphaned_job(job_id, job_file=job_file, task_path=task_file)
    assert result2["status"] in ("already_recovered", "not_orphan_candidate")
