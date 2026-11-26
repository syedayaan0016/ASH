"""Tests for automation.background_dev orchestration."""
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
                                time.sleep(0.5)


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


def test_heartbeat_during_long_step(monkeypatch):
    calls = []
    monkeypatch.setattr(bd, "heartbeat_task", lambda task_id: calls.append(task_id))

    with bd._heartbeat_during("task-1", interval=0.01):
        time.sleep(0.06)

    assert len(calls) >= 2
    assert all(task_id == "task-1" for task_id in calls)
