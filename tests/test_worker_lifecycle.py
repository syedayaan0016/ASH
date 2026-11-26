"""Tests for background_dev worker lifecycle management.

Covers registered -> running -> completed/failed transitions, duplicate
registration prevention, concurrent registration, shutdown, lock release,
job-file isolation, and cleanup after a failed thread start.

Workers remain in the registry with their terminal state until
shutdown_workers() releases the thread reference. Synchronization uses
events/barriers and bounded polling, never arbitrary sleeps.
"""
import json
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import automation.background_dev as bd


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def clean_workers():
    """Isolate the global worker registry and JOB_FILE for every test."""
    bd.shutdown_workers(timeout_seconds=2)
    original_job_file = bd.JOB_FILE
    try:
        yield
    finally:
        bd.shutdown_workers(timeout_seconds=2)
        bd.JOB_FILE = original_job_file


_counter = 0
_counter_lock = threading.Lock()


def _next_title(prefix="task"):
    global _counter
    with _counter_lock:
        _counter += 1
        return f"{prefix}-{_counter}"


def _make_job_file(tmp_path):
    return tmp_path / f"dev_jobs_lifecycle_{_next_title('file')}.json"


def _wait_for_state(job_id, expected_states, timeout=5.0):
    """Poll until the worker reaches one of the expected states."""
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = bd.get_worker_state(job_id)
        if last in expected_states:
            return last
        time.sleep(0.01)
    raise AssertionError(
        f"Timed out waiting for worker {job_id}: expected {expected_states}, got {last}"
    )


def _read_jobs(path):
    if not Path(path).exists():
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Successful worker completion
# ---------------------------------------------------------------------------

def test_worker_completes_successfully(tmp_path):
    title = _next_title("complete")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    entered = threading.Event()
    calls = []

    def fake_run(*args, **kwargs):
        entered.set()
        calls.append(kwargs.get("job_id"))
        return {"id": kwargs.get("job_id"), "status": "completed"}

    # Keep the patch installed until the worker has finished; the daemon
    # thread resolves run_development when it starts, not when it is created.
    with patch.object(bd, "run_development", side_effect=fake_run):
        job_id = bd.start_development(title, "desc", job_file=job_file)
        assert entered.wait(timeout=5)
        final = _wait_for_state(job_id, {bd.WORKER_COMPLETED})

    assert final == bd.WORKER_COMPLETED
    assert bd.is_worker_registered(job_id) is True  # stays until shutdown
    assert calls == [job_id]

    assert bd.shutdown_workers(timeout_seconds=1) == 0
    assert bd.get_worker_state(job_id) is None


# ---------------------------------------------------------------------------
# Worker exception -> failed state
# ---------------------------------------------------------------------------

def test_worker_exception_marks_failed(tmp_path):
    title = _next_title("fail")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    entered = threading.Event()

    def boom(*args, **kwargs):
        entered.set()
        raise RuntimeError("boom")

    with patch.object(bd, "run_development", side_effect=boom):
        job_id = bd.start_development(title, "desc", job_file=job_file)
        assert entered.wait(timeout=5)
        final = _wait_for_state(job_id, {bd.WORKER_FAILED})
        record = bd.get_job(job_id, job_file=job_file)

    assert final == bd.WORKER_FAILED
    assert record["status"] == "failed"
    assert bd.list_workers()[job_id]["state"] == bd.WORKER_FAILED
    assert bd.shutdown_workers(timeout_seconds=1) == 0


# ---------------------------------------------------------------------------
# Startup failure does not leave stale registered/running entries
# ---------------------------------------------------------------------------

def test_startup_failure_cleans_up(tmp_path):
    title = _next_title("startup-fail")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file
    original_set_job = bd._set_job

    def boom_set(job_id, **kwargs):
        if kwargs.get("status") == bd.WORKER_RUNNING:
            raise RuntimeError("startup exploded")
        return original_set_job(job_id, **kwargs)

    with patch.object(bd, "_set_job", side_effect=boom_set):
        job_id = bd.start_development(title, "desc", job_file=job_file)
        final = _wait_for_state(job_id, {bd.WORKER_FAILED})
        record = bd.get_job(job_id, job_file=job_file)

    assert final == bd.WORKER_FAILED
    assert record["status"] == "failed"
    assert all(w["state"] != bd.WORKER_RUNNING for w in bd.list_workers().values())
    assert bd.shutdown_workers(timeout_seconds=1) == 0


# ---------------------------------------------------------------------------
# Duplicate registration prevention
# ---------------------------------------------------------------------------

def test_duplicate_registration_raises():
    title = _next_title("dup")
    thread = threading.Thread(target=lambda: None)
    bd.register_worker("dup-id", thread, title)

    try:
        with pytest.raises(ValueError, match="already registered"):
            bd.register_worker("dup-id", thread, title)
    finally:
        bd.unregister_worker("dup-id")


def test_start_development_reuses_registered_or_running_job(tmp_path):
    title = _next_title("reuse")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    started = threading.Event()
    release = threading.Event()

    def slow_plan(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        return [{"title": "s", "description": "d"}]

    with patch("automation.background_dev.plan_task", side_effect=slow_plan):
        with patch.object(bd, "llm_chat", return_value="def x(): pass"):
            with patch.object(bd, "normalize_code", return_value="def x(): pass"):
                with patch.object(bd, "create_proposal",
                                  return_value={"path": "automation/proposals/x.py"}):
                    with patch.object(bd, "test_python_file",
                                      return_value={"passed": True, "error": None}):
                        with patch.object(bd, "add_task", return_value={"id": "t1"}):
                            with patch.object(bd, "update_task",
                                              return_value={"id": "t1"}):
                                first = bd.start_development(
                                    title, "desc", job_file=job_file
                                )
                                assert started.wait(timeout=5)
                                second = bd.start_development(
                                    title, "desc", job_file=job_file
                                )
                                assert first == second
                                release.set()
                                final = _wait_for_state(first, {bd.WORKER_COMPLETED})

    assert final == bd.WORKER_COMPLETED


# ---------------------------------------------------------------------------
# Concurrent registration
# ---------------------------------------------------------------------------

def test_concurrent_registration_unique_ids(tmp_path):
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file
    count = 10
    titles = [_next_title("parallel") for _ in range(count)]
    barrier = threading.Barrier(count, timeout=10)
    ready = threading.Event()
    ids = []
    calls = []
    guard = threading.Lock()

    def fake_run(*args, **kwargs):
        barrier.wait()
        with guard:
            calls.append(kwargs.get("job_id"))
            if len(calls) == count:
                ready.set()
        return {"id": kwargs.get("job_id"), "status": "completed"}

    def worker(title):
        job_id = bd.start_development(title, "desc", job_file=job_file)
        with guard:
            ids.append(job_id)

    with patch.object(bd, "run_development", side_effect=fake_run):
        threads = [threading.Thread(target=worker, args=(title,)) for title in titles]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert all(not thread.is_alive() for thread in threads)
        assert ready.wait(timeout=10)

        # Each distinct title gets one unique job id; no duplicate worker
        # registration collisions under concurrent start_development calls.
        assert len(ids) == count
        assert len(set(ids)) == count
        assert sorted(calls) == sorted(ids)
        for job_id in ids:
            assert _wait_for_state(job_id, {bd.WORKER_COMPLETED}) == bd.WORKER_COMPLETED


# ---------------------------------------------------------------------------
# Concurrent status queries
# ---------------------------------------------------------------------------

def test_concurrent_status_queries_consistent():
    title = _next_title("status")
    thread = threading.Thread(target=lambda: None)
    job_id = "status-id-" + title
    bd.register_worker(job_id, thread, title)
    bd.set_worker_state(job_id, bd.WORKER_RUNNING)

    results = []

    def query():
        for _ in range(50):
            results.append(bd.get_worker_state(job_id))

    threads = [threading.Thread(target=query) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert all(not thread.is_alive() for thread in threads)
    assert len(results) == 250
    assert all(state in bd.WORKER_STATES for state in results)


# ---------------------------------------------------------------------------
# Cleanup and deregistration
# ---------------------------------------------------------------------------

def test_unregister_idempotent():
    title = _next_title("idem")
    thread = threading.Thread(target=lambda: None)
    bd.register_worker("idem-id", thread, title)

    bd.unregister_worker("idem-id")
    bd.unregister_worker("idem-id")
    assert bd.get_worker_state("idem-id") is None


def test_list_workers_snapshot_isolated():
    title1 = _next_title("title-1")
    title2 = _next_title("title-2")
    thread1 = threading.Thread(target=lambda: None)
    thread2 = threading.Thread(target=lambda: None)
    jid1 = "w1-" + title1
    jid2 = "w2-" + title2
    bd.register_worker(jid1, thread1, title1)
    bd.register_worker(jid2, thread2, title2)
    bd.set_worker_state(jid1, bd.WORKER_RUNNING)

    snapshot = bd.list_workers()
    assert snapshot[jid1]["state"] == bd.WORKER_RUNNING
    assert snapshot[jid2]["state"] == bd.WORKER_REGISTERED
    assert snapshot[jid1]["title"] == title1
    assert snapshot[jid2]["title"] == title2

    snapshot[jid1]["state"] = "tampered"
    assert bd.get_worker_state(jid1) == bd.WORKER_RUNNING


# ---------------------------------------------------------------------------
# Shutdown during execution
# ---------------------------------------------------------------------------

def test_shutdown_waits_for_running_workers(tmp_path):
    title = _next_title("shutdown")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def slow_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        finished.set()
        return {"id": kwargs.get("job_id"), "status": "completed"}

    with patch.object(bd, "run_development", side_effect=slow_run):
        job_id = bd.start_development(title, "desc", job_file=job_file)
        assert started.wait(timeout=5)

        # A blocking worker cannot be forcibly killed; shutdown returns the
        # number still alive and drops its registry reference.
        assert bd.shutdown_workers(timeout_seconds=1) == 1
        assert bd.get_worker_state(job_id) is None

        release.set()
        assert finished.wait(timeout=5)

    assert bd.shutdown_workers(timeout_seconds=1) == 0


def test_repeated_shutdown_safe():
    thread = threading.Thread(target=lambda: None)
    thread.start()
    thread.join(timeout=5)
    bd.register_worker("finished-id", thread, _next_title("finished"))

    assert bd.shutdown_workers(timeout_seconds=1) == 0
    assert bd.shutdown_workers(timeout_seconds=1) == 0


def test_shutdown_does_not_deadlock_with_worker(tmp_path):
    title = _next_title("deadlock")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def slow_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        finished.set()
        return {"status": "completed"}

    with patch.object(bd, "run_development", side_effect=slow_run):
        bd.start_development(title, "desc", job_file=job_file)
        assert started.wait(timeout=5)

        # If shutdown joined while holding WORKER_REGISTRY_LOCK, the worker
        # could not finish and this would return a live worker forever.
        assert bd.shutdown_workers(timeout_seconds=1) == 1
        release.set()
        assert finished.wait(timeout=5)


# ---------------------------------------------------------------------------
# Lock release after exceptions
# ---------------------------------------------------------------------------

def test_locks_released_after_exception(tmp_path):
    title = _next_title("lock-fail")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    entered = threading.Event()

    def boom(*args, **kwargs):
        entered.set()
        raise RuntimeError("kaboom")

    with patch.object(bd, "run_development", side_effect=boom):
        job_id = bd.start_development(title, "desc", job_file=job_file)
        assert entered.wait(timeout=5)
        assert _wait_for_state(job_id, {bd.WORKER_FAILED}) == bd.WORKER_FAILED

    with bd.WORKER_REGISTRY_LOCK:
        pass
    with bd.JOB_LOCK:
        pass


# ---------------------------------------------------------------------------
# Worker state transitions are atomic
# ---------------------------------------------------------------------------

def test_state_transition_registered_to_running(tmp_path):
    title = _next_title("atomic")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    seen_states = []
    completed = threading.Event()
    entered = threading.Event()
    guard = threading.Lock()
    original_set = bd.set_worker_state

    def tracking_set(job_id, state):
        with guard:
            seen_states.append(state)
        result = original_set(job_id, state)
        if state == bd.WORKER_COMPLETED:
            completed.set()
        return result

    def fake_run(*args, **kwargs):
        entered.set()
        return {"status": "completed"}

    with patch.object(bd, "set_worker_state", side_effect=tracking_set):
        with patch.object(bd, "run_development", side_effect=fake_run):
            job_id = bd.start_development(title, "desc", job_file=job_file)
            assert entered.wait(timeout=5)
            assert completed.wait(timeout=5)

    assert bd.WORKER_RUNNING in seen_states
    assert bd.WORKER_COMPLETED in seen_states
    assert seen_states.index(bd.WORKER_RUNNING) < seen_states.index(bd.WORKER_COMPLETED)
    assert bd.get_worker_state(job_id) == bd.WORKER_COMPLETED


# ---------------------------------------------------------------------------
# State-file isolation
# ---------------------------------------------------------------------------

def test_start_development_honors_explicit_job_file(tmp_path):
    title = _next_title("explicit-file")
    explicit_file = tmp_path / "explicit_jobs.json"
    global_file = tmp_path / "global_jobs.json"
    bd.JOB_FILE = global_file

    entered = threading.Event()

    def fake_run(*args, **kwargs):
        entered.set()
        return {"id": kwargs.get("job_id"), "status": "completed"}

    with patch.object(bd, "run_development", side_effect=fake_run):
        job_id = bd.start_development(title, "desc", job_file=explicit_file)
        assert entered.wait(timeout=5)
        assert _wait_for_state(job_id, {bd.WORKER_COMPLETED}) == bd.WORKER_COMPLETED

    explicit_jobs = _read_jobs(explicit_file)
    global_jobs = _read_jobs(global_file)
    assert job_id in explicit_jobs
    assert job_id not in global_jobs
    assert bd.get_job(job_id, job_file=explicit_file) == explicit_jobs[job_id]
    assert bd.get_job(job_id) is None


def test_thread_start_failure_cleans_up(tmp_path):
    title = _next_title("thread-start-fail")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    with patch.object(bd.threading.Thread, "start",
                      side_effect=RuntimeError("cannot start")):
        with pytest.raises(RuntimeError, match="cannot start"):
            bd.start_development(title, "desc", job_file=job_file)

    assert all(w["title"] != title for w in bd.list_workers().values())
    jobs = _read_jobs(job_file)
    failed = [job for job in jobs.values() if job.get("title") == title]
    assert len(failed) == 1
    assert failed[0]["status"] == bd.WORKER_FAILED


def test_registration_failure_cleans_up(tmp_path):
    title = _next_title("register-fail")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    with patch.object(bd, "register_worker",
                      side_effect=ValueError("registry unavailable")):
        with pytest.raises(ValueError, match="registry unavailable"):
            bd.start_development(title, "desc", job_file=job_file)

    assert all(w["title"] != title for w in bd.list_workers().values())
    jobs = _read_jobs(job_file)
    failed = [job for job in jobs.values() if job.get("title") == title]
    assert len(failed) == 1
    assert failed[0]["status"] == bd.WORKER_FAILED
