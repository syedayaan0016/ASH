"""Tests for background_dev worker lifecycle management.

Covers registered -> running -> completed/failed transitions, duplicate
registration prevention, concurrent registration, shutdown, lock release,
job-file isolation, and cleanup after a failed thread start.

Workers remain in the registry with their terminal state until
shutdown_workers() releases the thread reference. Synchronization uses
events/barriers and bounded polling, never arbitrary sleeps.
"""
import json
import os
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
    bd.shutdown_workers(timeout_seconds=5)
    original_job_file = bd.JOB_FILE
    try:
        yield
    finally:
        bd.shutdown_workers(timeout_seconds=5)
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

        # A blocking worker cannot be forcibly killed; shutdown reports it as
        # still alive and keeps its registry entry.
        assert bd.shutdown_workers(timeout_seconds=1) == 1
        assert bd.get_worker_state(job_id) == bd.WORKER_RUNNING
        assert bd.is_worker_registered(job_id) is True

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


# ---------------------------------------------------------------------------
# Lifecycle race and cleanup semantics
# ---------------------------------------------------------------------------

def _worker_done_event(job_id):
    with bd.WORKER_REGISTRY_LOCK:
        entry = bd.WORKER_REGISTRY.get(job_id)
        return entry["done"] if entry is not None else None


def _worker_reaped_event(job_id):
    with bd.WORKER_REGISTRY_LOCK:
        entry = bd.WORKER_REGISTRY.get(job_id)
        return entry["reaped"] if entry is not None else None


def test_cleanup_does_not_unregister_running_worker(tmp_path):
    title = _next_title("cleanup-running")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    started = threading.Event()
    release = threading.Event()

    def slow_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        return {"id": kwargs.get("job_id"), "status": "completed"}

    with patch.object(bd, "run_development", side_effect=slow_run):
        job_id = bd.start_development(title, "desc", job_file=job_file)
        assert started.wait(timeout=5)

        bd.unregister_worker(job_id)
        assert bd.is_worker_registered(job_id) is True
        assert bd.get_worker_state(job_id) == bd.WORKER_RUNNING
        assert bd.list_workers()[job_id]["thread_alive"] is True

        release.set()
        done = _worker_done_event(job_id)
        assert done is not None and done.wait(timeout=5)
        assert bd.get_worker_state(job_id) == bd.WORKER_COMPLETED
        reaped = _worker_reaped_event(job_id)
        assert reaped is not None and reaped.wait(timeout=5)
        with bd.WORKER_REGISTRY_LOCK:
            assert bd.WORKER_REGISTRY[job_id]["thread"] is None
        assert bd.list_workers()[job_id]["thread_alive"] is False

    assert bd.shutdown_workers(timeout_seconds=1) == 0


def test_completion_races_with_cleanup(tmp_path):
    title = _next_title("completion-race")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    started = threading.Event()
    release = threading.Event()

    def slow_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        return {"id": kwargs.get("job_id"), "status": "completed"}

    original_set = bd.set_worker_state

    def racing_set(job_id, state):
        if state == bd.WORKER_COMPLETED:
            bd.unregister_worker(job_id)
        return original_set(job_id, state)

    with patch.object(bd, "run_development", side_effect=slow_run):
        with patch.object(bd, "set_worker_state", side_effect=racing_set):
            job_id = bd.start_development(title, "desc", job_file=job_file)
            assert started.wait(timeout=5)
            release.set()
            done = _worker_done_event(job_id)
            assert done is not None and done.wait(timeout=5)

    assert bd.get_worker_state(job_id) == bd.WORKER_COMPLETED
    reaped = _worker_reaped_event(job_id)
    assert reaped is not None and reaped.wait(timeout=5)
    with bd.WORKER_REGISTRY_LOCK:
        assert bd.WORKER_REGISTRY[job_id]["thread"] is None
    assert bd.shutdown_workers(timeout_seconds=1) == 0


def test_failure_races_with_cleanup(tmp_path):
    title = _next_title("failure-race")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    started = threading.Event()
    release = threading.Event()

    def failing_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        raise RuntimeError("boom")

    original_set = bd.set_worker_state

    def racing_set(job_id, state):
        if state == bd.WORKER_FAILED:
            bd.unregister_worker(job_id)
        return original_set(job_id, state)

    with patch.object(bd, "run_development", side_effect=failing_run):
        with patch.object(bd, "set_worker_state", side_effect=racing_set):
            job_id = bd.start_development(title, "desc", job_file=job_file)
            assert started.wait(timeout=5)
            release.set()
            done = _worker_done_event(job_id)
            assert done is not None and done.wait(timeout=5)

    assert bd.get_worker_state(job_id) == bd.WORKER_FAILED
    record = bd.get_job(job_id, job_file=job_file)
    assert record["status"] == "failed"
    reaped = _worker_reaped_event(job_id)
    assert reaped is not None and reaped.wait(timeout=5)
    with bd.WORKER_REGISTRY_LOCK:
        assert bd.WORKER_REGISTRY[job_id]["thread"] is None
    assert bd.shutdown_workers(timeout_seconds=1) == 0


def test_shutdown_timeout_retains_live_worker(tmp_path):
    title = _next_title("shutdown-timeout")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    started = threading.Event()
    release = threading.Event()

    def slow_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        return {"id": kwargs.get("job_id"), "status": "completed"}

    with patch.object(bd, "run_development", side_effect=slow_run):
        job_id = bd.start_development(title, "desc", job_file=job_file)
        assert started.wait(timeout=5)

        assert bd.shutdown_workers(timeout_seconds=1) == 1
        assert bd.is_worker_registered(job_id) is True
        assert bd.get_worker_state(job_id) == bd.WORKER_RUNNING
        assert bd.list_workers()[job_id]["thread_alive"] is True

        release.set()
        done = _worker_done_event(job_id)
        assert done is not None and done.wait(timeout=5)
        assert bd.get_worker_state(job_id) == bd.WORKER_COMPLETED
        # The completion Event is set before the thread actually exits; the
        # reaper releases the reference only after a join confirms termination.
        # Waiting on "done" alone races with that reaper under load.
        reaped = _worker_reaped_event(job_id)
        assert reaped is not None and reaped.wait(timeout=5)
        with bd.WORKER_REGISTRY_LOCK:
            thread = bd.WORKER_REGISTRY.get(job_id, {}).get("thread")
        if thread is not None:
            thread.join(timeout=5)
        assert bd.list_workers()[job_id]["thread_alive"] is False

    assert bd.shutdown_workers(timeout_seconds=1) == 0
    assert bd.get_worker_state(job_id) is None


def test_terminal_state_observable_after_thread_release(tmp_path):
    title = _next_title("terminal-observable")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    entered = threading.Event()

    def fake_run(*args, **kwargs):
        entered.set()
        return {"id": kwargs.get("job_id"), "status": "completed"}

    with patch.object(bd, "run_development", side_effect=fake_run):
        job_id = bd.start_development(title, "desc", job_file=job_file)
        assert entered.wait(timeout=5)
        done = _worker_done_event(job_id)
        assert done is not None and done.wait(timeout=5)

    assert bd.get_worker_state(job_id) == bd.WORKER_COMPLETED
    assert bd.is_worker_registered(job_id) is True
    # The completion Event does not mean the thread has exited: the Thread
    # reference is released only after a join confirms termination.
    with bd.WORKER_REGISTRY_LOCK:
        entry = bd.WORKER_REGISTRY[job_id]
        reaped = entry["reaped"]
        thread = entry["thread"]
    if thread is not None:
        thread.join(timeout=5)
    assert reaped.wait(timeout=5)
    with bd.WORKER_REGISTRY_LOCK:
        assert bd.WORKER_REGISTRY[job_id]["thread"] is None
    assert bd.list_workers()[job_id]["thread_alive"] is False
    assert bd.shutdown_workers(timeout_seconds=1) == 0


def test_teardown_releases_blocked_worker(tmp_path):
    title = _next_title("teardown-blocked")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    started = threading.Event()
    release = threading.Event()

    def slow_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        return {"id": kwargs.get("job_id"), "status": "completed"}

    with patch.object(bd, "run_development", side_effect=slow_run):
        job_id = bd.start_development(title, "desc", job_file=job_file)
        assert started.wait(timeout=5)
        release.set()
        done = _worker_done_event(job_id)
        assert done is not None and done.wait(timeout=5)
        assert bd.get_worker_state(job_id) == bd.WORKER_COMPLETED


# ---------------------------------------------------------------------------
# C1 — thread reference released only after confirmed termination
# ---------------------------------------------------------------------------

def test_thread_reference_released_only_after_join(tmp_path):
    title = _next_title("join-release")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    release_state = threading.Event()
    original_set = bd.set_worker_state

    def gated_set(jid, state):
        applied = original_set(jid, state)
        if state == bd.WORKER_COMPLETED:
            # Hold the wrapper open after "done" fires: the thread is still
            # alive here, so the Event alone must not trigger cleanup.
            assert release_state.wait(timeout=10)
        return applied

    with patch.object(bd, "run_development", side_effect=lambda *a, **k: {"status": "completed"}):
        with patch.object(bd, "set_worker_state", side_effect=gated_set):
            job_id = bd.start_development(title, "desc", job_file=job_file)
            done = _worker_done_event(job_id)
            assert done is not None and done.wait(timeout=5)

            with bd.WORKER_REGISTRY_LOCK:
                entry = bd.WORKER_REGISTRY[job_id]
                thread = entry["thread"]
                reaped = entry["reaped"]
            assert thread is not None
            assert thread.is_alive() is True
            assert reaped.is_set() is False
            assert bd.list_workers()[job_id]["thread_alive"] is True
            release_state.set()

    thread.join(timeout=5)
    assert not thread.is_alive()
    assert reaped.wait(timeout=5)
    with bd.WORKER_REGISTRY_LOCK:
        assert bd.WORKER_REGISTRY[job_id]["thread"] is None
    assert bd.get_worker_state(job_id) == bd.WORKER_COMPLETED
    assert bd.shutdown_workers(timeout_seconds=1) == 0


# ---------------------------------------------------------------------------
# C2 — atomic registration/start vs shutdown
# ---------------------------------------------------------------------------

def test_registration_rejected_during_shutdown(tmp_path):
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file
    thread = threading.Thread(target=lambda: None)

    with bd._WORKER_LIFECYCLE_LOCK:
        bd._WORKER_SHUTDOWN_SESSIONS = 1
        try:
            with pytest.raises(RuntimeError):
                bd.start_development(_next_title("shutdown-reject"), "desc", job_file=job_file)
            with pytest.raises(RuntimeError):
                bd.register_worker("rejected-worker", thread, "rejected-title")
        finally:
            bd._WORKER_SHUTDOWN_SESSIONS = 0

    with bd.WORKER_REGISTRY_LOCK:
        assert "rejected-worker" not in bd.WORKER_REGISTRY
    assert bd.shutdown_workers(timeout_seconds=1) == 0


def test_shutdown_preserves_registered_not_started_worker(tmp_path):
    job_id = _next_title("registered-not-started")
    thread = threading.Thread(target=lambda: None)  # deliberately never started
    bd.register_worker(job_id, thread, "registered-title")

    try:
        assert bd.shutdown_workers(timeout_seconds=1) == 0
        assert bd.is_worker_registered(job_id) is True
        assert bd.get_worker_state(job_id) == bd.WORKER_REGISTERED
        assert bd.list_workers()[job_id]["thread_alive"] is False
    finally:
        bd.unregister_worker(job_id)


def test_start_waits_for_shutdown_boundary(tmp_path):
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file
    gate = threading.Event()
    release = threading.Event()
    started = {}

    def hold_boundary():
        with bd._WORKER_LIFECYCLE_LOCK:
            bd._WORKER_SHUTDOWN_SESSIONS = 1
            gate.set()
            assert release.wait(timeout=10)
            bd._WORKER_SHUTDOWN_SESSIONS = 0

    def starter():
        started["id"] = bd.start_development(
            _next_title("boundary"), "desc", job_file=job_file
        )

    holder = threading.Thread(target=hold_boundary)
    worker = threading.Thread(target=starter)
    with patch.object(bd, "run_development", side_effect=lambda *a, **k: {"status": "completed"}):
        holder.start()
        assert gate.wait(timeout=5)
        worker.start()
        worker.join(timeout=0.3)
        # The lock is held by holder, so start cannot pass the boundary.
        assert worker.is_alive() is True
        assert "id" not in started
        release.set()
        worker.join(timeout=5)
        holder.join(timeout=5)

        # Keep the patch active until the daemon worker has actually run;
        # otherwise it would fall through to the real run_development.
        done = _worker_done_event(started["id"])
        assert done is not None and done.wait(timeout=5)
        reaped = _worker_reaped_event(started["id"])
        assert reaped is not None and reaped.wait(timeout=5)

    assert worker.is_alive() is False
    assert holder.is_alive() is False
    assert started["id"] in bd.list_workers()
    assert bd.get_worker_state(started["id"]) == bd.WORKER_COMPLETED
    assert bd.shutdown_workers(timeout_seconds=5) == 0


def test_concurrent_shutdowns_keep_flag_until_last_returns(tmp_path):
    """One shutdown finishing must not reopen registration for another."""
    started = threading.Event()
    release = threading.Event()

    def blocked_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=15)
        return {"status": "completed"}

    with patch.object(bd, "run_development", side_effect=blocked_run):
        job_file = _make_job_file(tmp_path)
        bd.JOB_FILE = job_file
        job_id = bd.start_development(_next_title("parallel-shutdown"), "desc", job_file=job_file)
        assert started.wait(timeout=5)

    with bd.WORKER_REGISTRY_LOCK:
        worker_thread = bd.WORKER_REGISTRY[job_id]["thread"]

    real_join = threading.Thread.join
    join_gates = [threading.Event(), threading.Event()]
    gate_entered = [threading.Event(), threading.Event()]
    join_calls = [0]
    join_lock = threading.Lock()

    def gated_join(self, timeout=None):
        # Only shutdown joins pass a timeout; the reaper joins with None.
        if timeout is not None and self is worker_thread:
            with join_lock:
                index = min(join_calls[0], len(join_gates) - 1)
                join_calls[0] += 1
            gate_entered[index].set()
            assert join_gates[index].wait(timeout=15)
            return real_join(self, 0)
        return real_join(self, timeout=timeout)

    first_done = threading.Event()
    second_done = threading.Event()

    def shutdown_first():
        bd.shutdown_workers(timeout_seconds=1)
        first_done.set()

    def shutdown_second():
        bd.shutdown_workers(timeout_seconds=1)
        second_done.set()

    with patch.object(threading.Thread, "join", gated_join):
        first = threading.Thread(target=shutdown_first)
        second = threading.Thread(target=shutdown_second)
        first.start()
        assert gate_entered[0].wait(timeout=5)
        second.start()
        assert gate_entered[1].wait(timeout=5)

        join_gates[0].set()
        assert first_done.wait(timeout=5)

        # First shutdown is done, second is still joining: the boundary must
        # remain closed.
        assert bd._WORKER_SHUTDOWN_SESSIONS == 1
        with pytest.raises(RuntimeError):
            bd.register_worker("rejected-mid-shutdown", threading.Thread(target=lambda: None), "r")

        join_gates[1].set()
        release.set()
        assert second_done.wait(timeout=5)

    first.join(timeout=5)
    second.join(timeout=5)
    assert not first.is_alive() and not second.is_alive()
    assert bd._WORKER_SHUTDOWN_SESSIONS == 0
    # Registration succeeds only once the final shutdown has finished.
    bd.register_worker("allowed-after-shutdown", threading.Thread(target=lambda: None), "ok")
    bd.unregister_worker("allowed-after-shutdown")
    assert bd.shutdown_workers(timeout_seconds=5) == 0


def test_shutdown_budget_bounds_lock_wait(tmp_path):
    """Time spent waiting for the boundary counts against the one budget."""
    started = threading.Event()
    release = threading.Event()

    def blocked_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=15)
        return {"status": "completed"}

    with patch.object(bd, "run_development", side_effect=blocked_run):
        job_file = _make_job_file(tmp_path)
        bd.JOB_FILE = job_file
        bd.start_development(_next_title("busy-boundary"), "desc", job_file=job_file)
        assert started.wait(timeout=5)

        lock_held = threading.Event()
        unlock = threading.Event()

        def hold_boundary():
            with bd._WORKER_LIFECYCLE_LOCK:
                lock_held.set()
                assert unlock.wait(timeout=15)

        holder = threading.Thread(target=hold_boundary)
        holder.start()
        assert lock_held.wait(timeout=5)

        try:
            before = time.monotonic()
            alive = bd.shutdown_workers(timeout_seconds=0.2)
            elapsed = time.monotonic() - before
        finally:
            unlock.set()
            holder.join(timeout=5)

        assert alive >= 1, "live worker should be reported when boundary is busy"
        assert elapsed < 1.0, f"lock wait escaped the budget: {elapsed}s"
        assert bd._WORKER_SHUTDOWN_SESSIONS == 0

    release.set()
    assert bd.shutdown_workers(timeout_seconds=5) == 0


def test_shutdown_exception_releases_session(tmp_path):
    """An exceptional exit must decrement the session exactly once."""
    started = threading.Event()
    release = threading.Event()

    def blocked_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=15)
        return {"status": "completed"}

    with patch.object(bd, "run_development", side_effect=blocked_run):
        job_file = _make_job_file(tmp_path)
        bd.JOB_FILE = job_file
        job_id = bd.start_development(_next_title("exception-shutdown"), "desc", job_file=job_file)
        assert started.wait(timeout=5)

    with bd.WORKER_REGISTRY_LOCK:
        worker_thread = bd.WORKER_REGISTRY[job_id]["thread"]

    real_join = threading.Thread.join

    def raising_join(self, timeout=None):
        if timeout is not None and self is worker_thread:
            raise RuntimeError("join failed")
        return real_join(self, timeout=timeout)

    with patch.object(threading.Thread, "join", raising_join):
        with pytest.raises(RuntimeError, match="join failed"):
            bd.shutdown_workers(timeout_seconds=1)

    assert bd._WORKER_SHUTDOWN_SESSIONS == 0
    bd.register_worker("after-exception", threading.Thread(target=lambda: None), "ok")
    bd.unregister_worker("after-exception")
    release.set()
    assert bd.shutdown_workers(timeout_seconds=5) == 0


def test_workers_finish_around_deadline(tmp_path):
    """A worker finishing just before the deadline is cleaned up; one after is not."""
    early_started = threading.Event()
    early_finish = threading.Event()
    late_started = threading.Event()
    late_release = threading.Event()

    def mixed_run(title, *args, **kwargs):
        if "early" in title:
            early_started.set()
            assert early_finish.wait(timeout=10)
            return {"status": "completed"}
        late_started.set()
        assert late_release.wait(timeout=10)
        return {"status": "completed"}

    with patch.object(bd, "run_development", side_effect=mixed_run):
        job_file = _make_job_file(tmp_path)
        bd.JOB_FILE = job_file
        early_id = bd.start_development(_next_title("early"), "desc", job_file=job_file)
        late_id = bd.start_development(_next_title("late"), "desc", job_file=job_file)
        assert early_started.wait(timeout=5)
        assert late_started.wait(timeout=5)

        early_finish.set()
        assert _wait_for_state(early_id, {bd.WORKER_COMPLETED})

        assert bd.shutdown_workers(timeout_seconds=0.3) == 1
        assert bd.is_worker_registered(early_id) is False
        assert bd.is_worker_registered(late_id) is True
        assert bd.get_worker_state(late_id) == bd.WORKER_RUNNING

    late_release.set()
    assert bd.shutdown_workers(timeout_seconds=5) == 0
    assert bd.is_worker_registered(late_id) is False


def test_concurrent_shutdowns_have_independent_deadlines(tmp_path):
    count = 2
    started = [threading.Event() for _ in range(count)]
    release = threading.Event()
    counter = [0]
    counter_lock = threading.Lock()

    def blocked_run(*args, **kwargs):
        with counter_lock:
            index = counter[0]
            counter[0] += 1
        started[index].set()
        assert release.wait(timeout=15)
        return {"status": "completed"}

    with patch.object(bd, "run_development", side_effect=blocked_run):
        for _ in range(count):
            job_file = _make_job_file(tmp_path)
            bd.JOB_FILE = job_file
            bd.start_development(_next_title("independent"), "desc", job_file=job_file)
        assert all(event.wait(timeout=5) for event in started)

        barrier = threading.Barrier(3)
        results = {}
        done = {"short": threading.Event(), "long": threading.Event()}

        def shutdown(name, budget):
            barrier.wait()
            before = time.monotonic()
            survivors = bd.shutdown_workers(timeout_seconds=budget)
            results[name] = (survivors, time.monotonic() - before)
            done[name].set()

        short = threading.Thread(target=shutdown, args=("short", 0.15))
        long = threading.Thread(target=shutdown, args=("long", 0.6))
        short.start()
        long.start()
        barrier.wait()
        assert done["short"].wait(timeout=5)
        assert done["long"].wait(timeout=5)
        short.join(timeout=5)
        long.join(timeout=5)

    assert results["short"][0] == count
    assert results["long"][0] == count
    assert results["short"][1] < results["long"][1]
    assert results["short"][1] < 0.5, f"short budget not honored: {results['short'][1]}"
    assert bd._WORKER_SHUTDOWN_SESSIONS == 0
    release.set()
    assert bd.shutdown_workers(timeout_seconds=5) == 0


def test_reaper_shutdown_cleanup_race(tmp_path):
    """Concurrent shutdowns and the reaper may release the same worker safely."""
    entered = threading.Event()

    def instant_run(*args, **kwargs):
        entered.set()
        return {"status": "completed"}

    with patch.object(bd, "run_development", side_effect=instant_run):
        job_file = _make_job_file(tmp_path)
        bd.JOB_FILE = job_file
        job_id = bd.start_development(_next_title("reaper-race"), "desc", job_file=job_file)
        assert entered.wait(timeout=5)

        racer_count = 8
        barrier = threading.Barrier(racer_count)
        errors = []

        def racer():
            try:
                barrier.wait()
                bd.shutdown_workers(timeout_seconds=0.2)
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        racers = [threading.Thread(target=racer) for _ in range(racer_count)]
        for racer_thread in racers:
            racer_thread.start()
        for racer_thread in racers:
            racer_thread.join(timeout=5)

        assert errors == []
        assert all(not racer_thread.is_alive() for racer_thread in racers)
        assert bd._WORKER_SHUTDOWN_SESSIONS == 0

    # Either the reaper is still holding the entry, or a shutdown already
    # cleaned it up completely; both are valid outcomes of the race.
    reaped = _worker_reaped_event(job_id)
    if reaped is not None:
        assert reaped.wait(timeout=5)
    assert bd.shutdown_workers(timeout_seconds=5) == 0
    assert bd.is_worker_registered(job_id) is False


# ---------------------------------------------------------------------------
# C4 — explicit, safe state transitions
# ---------------------------------------------------------------------------

def test_invalid_state_transitions_rejected(tmp_path):
    job_id = _next_title("transitions")
    thread = threading.Thread(target=lambda: None)  # never started
    bd.register_worker(job_id, thread, "transition-title")

    try:
        # Terminal and non-sequential transitions are rejected as no-ops.
        assert bd.set_worker_state(job_id, bd.WORKER_COMPLETED) is False
        assert bd.get_worker_state(job_id) == bd.WORKER_REGISTERED
        assert bd.set_worker_state(job_id, bd.WORKER_RUNNING) is True
        assert bd.set_worker_state(job_id, bd.WORKER_COMPLETED) is True
        assert bd.set_worker_state(job_id, bd.WORKER_RUNNING) is False
        assert bd.get_worker_state(job_id) == bd.WORKER_COMPLETED
        # Idempotent terminal updates stay compatible with existing callers.
        assert bd.set_worker_state(job_id, bd.WORKER_COMPLETED) is True
        with pytest.raises(ValueError):
            bd.set_worker_state(job_id, "not-a-state")
    finally:
        bd.unregister_worker(job_id)


def test_failed_worker_cannot_be_restarted(tmp_path):
    job_id = _next_title("failed-terminal")
    thread = threading.Thread(target=lambda: None)
    bd.register_worker(job_id, thread, "failed-title")

    try:
        assert bd.set_worker_state(job_id, bd.WORKER_FAILED) is True
        assert bd.set_worker_state(job_id, bd.WORKER_RUNNING) is False
        assert bd.set_worker_state(job_id, bd.WORKER_COMPLETED) is False
        assert bd.get_worker_state(job_id) == bd.WORKER_FAILED
    finally:
        bd.unregister_worker(job_id)


# ---------------------------------------------------------------------------
# C3 — one overall shutdown deadline and accurate reporting
# ---------------------------------------------------------------------------

def test_shutdown_overall_deadline_bounds_wall_clock(tmp_path):
    count = 4
    budget = 0.4
    started = [threading.Event() for _ in range(count)]
    release = threading.Event()
    counter = [0]
    counter_lock = threading.Lock()

    def blocked_run(*args, **kwargs):
        with counter_lock:
            index = counter[0]
            counter[0] += 1
        started[index].set()
        assert release.wait(timeout=10)
        return {"status": "completed"}

    with patch.object(bd, "run_development", side_effect=blocked_run):
        for _ in range(count):
            job_file = _make_job_file(tmp_path)
            bd.JOB_FILE = job_file
            bd.start_development(_next_title("deadline"), "desc", job_file=job_file)
        assert all(event.wait(timeout=5) for event in started)

        before = time.monotonic()
        alive = bd.shutdown_workers(timeout_seconds=budget)
        elapsed = time.monotonic() - before

    # Every worker is blocked: all must be reported alive, yet the whole call
    # must fit in roughly one budget, not count * budget.
    assert alive == count
    assert elapsed >= budget * 0.5, f"shutdown did not wait for the budget: {elapsed}"
    assert elapsed < (count - 1) * budget, f"per-worker timeouts leaked: {elapsed}"

    release.set()
    assert bd.shutdown_workers(timeout_seconds=5) == 0


def test_shutdown_reports_only_surviving_workers(tmp_path):
    blockers = 2
    finishers = 2
    blocked_started = [threading.Event() for _ in range(blockers)]
    fast_done = [threading.Event() for _ in range(finishers)]
    release = threading.Event()
    counts = {"blocked": 0, "fast": 0}
    counts_lock = threading.Lock()

    def mixed_run(title, *args, **kwargs):
        if "blocked" in title:
            with counts_lock:
                index = counts["blocked"]
                counts["blocked"] += 1
            blocked_started[index].set()
            assert release.wait(timeout=10)
            return {"status": "completed"}
        with counts_lock:
            index = counts["fast"]
            counts["fast"] += 1
        fast_done[index].set()
        return {"status": "completed"}

    blocked_ids = []
    fast_ids = []
    with patch.object(bd, "run_development", side_effect=mixed_run):
        for _ in range(blockers):
            job_file = _make_job_file(tmp_path)
            bd.JOB_FILE = job_file
            blocked_ids.append(
                bd.start_development(_next_title("blocked"), "desc", job_file=job_file)
            )
        for _ in range(finishers):
            job_file = _make_job_file(tmp_path)
            bd.JOB_FILE = job_file
            fast_ids.append(
                bd.start_development(_next_title("fast"), "desc", job_file=job_file)
            )

        assert all(event.wait(timeout=5) for event in blocked_started)
        assert all(event.wait(timeout=5) for event in fast_done)
        for job_id in fast_ids:
            assert _wait_for_state(job_id, {bd.WORKER_COMPLETED})

        assert bd.shutdown_workers(timeout_seconds=0.3) == blockers

    # Workers that finished inside the budget were cleaned up and are not
    # counted; the blocked ones are still registered and observable.
    for job_id in fast_ids:
        assert bd.is_worker_registered(job_id) is False
    for job_id in blocked_ids:
        assert bd.is_worker_registered(job_id) is True
        assert bd.get_worker_state(job_id) == bd.WORKER_RUNNING
        assert bd.list_workers()[job_id]["thread_alive"] is True

    release.set()
    assert bd.shutdown_workers(timeout_seconds=5) == 0
    for job_id in blocked_ids:
        assert bd.get_worker_state(job_id) is None


def test_shutdown_zero_timeout_reports_live_workers_immediately(tmp_path):
    started = threading.Event()
    release = threading.Event()

    def blocked_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        return {"status": "completed"}

    with patch.object(bd, "run_development", side_effect=blocked_run):
        job_file = _make_job_file(tmp_path)
        bd.JOB_FILE = job_file
        job_id = bd.start_development(_next_title("zero-timeout"), "desc", job_file=job_file)
        assert started.wait(timeout=5)
        assert bd.get_worker_state(job_id) == bd.WORKER_RUNNING

        before = time.monotonic()
        assert bd.shutdown_workers(timeout_seconds=0) == 1
        assert time.monotonic() - before < 0.3

    assert bd.is_worker_registered(job_id) is True
    assert bd.list_workers()[job_id]["thread_alive"] is True
    release.set()
    assert bd.shutdown_workers(timeout_seconds=5) == 0


# ---------------------------------------------------------------------------
# Orphan recovery: ownership verification / concurrency / idempotency
# ---------------------------------------------------------------------------

def test_pid_reuse_proc_start_mismatch_treated_as_dead(tmp_path):
    """PID reuse must not be treated as the same live owner."""
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    stale_id = "reuse1"
    bd._save_jobs({
        stale_id: {
            "id": stale_id,
            "title": "pid-reuse-title",
            "description": "desc",
            "status": "running",
            "started_at": "2000-01-01T00:00:00+00:00",
            "updated_at": "2000-01-01T00:00:00+00:00",
            "owner": {"pid": os.getpid(), "proc_start": "999999999", "nonce": "n1"},
        }
    }, job_file=job_file)

    # Same PID is alive (this process) but proc_start mismatches => DEAD, not live.
    with patch("automation.background_dev.plan_task", return_value=[]):
        with patch("automation.background_dev.add_task", return_value={"id": "t-reuse"}):
            with patch("automation.background_dev.update_task", return_value={"id": "t-reuse"}):
                new_id = bd.start_development("pid-reuse-title", "desc", job_file=job_file)
                assert new_id != stale_id
                assert bd.shutdown_workers(timeout_seconds=5) == 0

    jobs = bd._load_jobs(job_file)
    assert jobs[stale_id]["status"] == "failed"
    assert "owner process identity verified dead" in jobs[stale_id]["recovery"]["reason"]


def test_paused_idle_worker_not_recovered_when_owner_verified_live(tmp_path):
    """An alive but idle/paused worker must not be treated as orphaned."""
    title = _next_title("paused")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    started = threading.Event()
    release = threading.Event()

    def slow_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        return {"id": kwargs.get("job_id"), "status": "completed"}

    with patch.object(bd, "run_development", side_effect=slow_run):
        job_id = bd.start_development(title, "desc", job_file=job_file)
        assert started.wait(timeout=5)

        # While worker is alive but idle, duplicate start must reuse it.
        second = bd.start_development(title, "desc", job_file=job_file)
        assert second == job_id

        # Explicit recovery must refuse (owner is live).
        result = bd.recover_orphaned_job(job_id, job_file=job_file, task_path=tmp_path / "tasks.json")
        assert result["status"] == "skipped_live_owner"

        release.set()
        assert bd.shutdown_workers(timeout_seconds=5) == 0


def test_legacy_record_unknown_ownership_not_auto_recovered(tmp_path):
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    stale_id = "legacy2"
    bd._save_jobs({
        stale_id: {
            "id": stale_id,
            "title": "legacy-unknown",
            "status": "running",
            "started_at": "2000-01-01T00:00:00+00:00",
            "updated_at": "2000-01-01T00:00:00+00:00",
            # no owner
        }
    }, job_file=job_file)

    with pytest.raises(RuntimeError, match="unknown ownership"):
        bd.start_development("legacy-unknown", "desc", job_file=job_file)

    jobs = bd._load_jobs(job_file)
    assert jobs[stale_id]["status"] == "running"


def test_concurrent_starts_same_title_single_job(tmp_path):
    """Cross-thread concurrent starts must not create duplicate active jobs."""
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file
    title = _next_title("concurrent-start")

    started = threading.Event()
    release = threading.Event()

    def slow_run(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        return {"status": "completed"}

    results = []
    errors = []
    barrier = threading.Barrier(5)

    def starter():
        try:
            barrier.wait(timeout=5)
            results.append(bd.start_development(title, "desc", job_file=job_file))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    with patch.object(bd, "run_development", side_effect=slow_run):
        threads = [threading.Thread(target=starter) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        release.set()
        assert bd.shutdown_workers(timeout_seconds=5) == 0

    assert errors == []
    assert len(results) == 5
    assert len(set(results)) == 1
    jobs = bd._load_jobs(job_file)
    matching = [j for j in jobs.values() if j.get("title") == title]
    # one active/created job record for the title (plus no duplicates)
    assert len(matching) == 1


def test_recover_orphaned_job_interrupted_recovery_is_idempotent(tmp_path):
    """Crash after intent-before-finalize should be resumable/idempotent."""
    job_file = _make_job_file(tmp_path)
    task_file = tmp_path / "tasks.json"
    bd.JOB_FILE = job_file

    job_id = "job-int"
    owner = {"pid": 99999999, "proc_start": "1", "nonce": "nonce-int"}
    bd._save_jobs({
        job_id: {
            "id": job_id,
            "title": "t",
            "status": "running",
            "task_id": "task-int",
            "owner": owner,
            "started_at": "2000-01-01T00:00:00+00:00",
            "updated_at": "2000-01-01T00:00:00+00:00",
            "recovery": {
                "state": "intent",
                "recovery_id": "rid-int",
                "reason": "orphaned: owner process identity verified dead",
                "classification": "dead",
                "owner_snapshot": owner,
                "task_id": "task-int",
                "started_at": "2000-01-01T00:00:00+00:00",
                "updated_at": "2000-01-01T00:00:00+00:00",
            },
        }
    }, job_file=job_file)
    task_file.write_text(__import__("json").dumps([{
        "id": "task-int", "status": "in_progress", "active_job_id": "job-int", "active_owner_nonce": "nonce-int",
        "created_at": "2000-01-01T00:00:00+00:00", "updated_at": "2000-01-01T00:00:00+00:00"
    }]), encoding="utf-8")

    # First call resumes interrupted recovery.
    result = bd.recover_orphaned_job(job_id, job_file=job_file, task_path=task_file)
    assert result["status"] == "recovered"
    assert result["task"]["status"] == "reconciled"

    # Second call is idempotent.
    result2 = bd.recover_orphaned_job(job_id, job_file=job_file, task_path=task_file)
    assert result2["status"] in ("already_recovered", "not_orphan_candidate")
    tasks = __import__("json").loads(task_file.read_text(encoding="utf-8"))
    assert tasks[0]["status"] == "blocked"


def test_recover_orphaned_job_rejects_mismatched_owner_nonce(tmp_path):
    job_file = _make_job_file(tmp_path)
    task_file = tmp_path / "tasks.json"
    bd.JOB_FILE = job_file

    job_id = "job-nonce"
    owner = {"pid": 99999999, "proc_start": "1", "nonce": "nonce-a"}
    bd._save_jobs({
        job_id: {
            "id": job_id,
            "title": "t",
            "status": "running",
            "task_id": "task-nonce",
            "owner": owner,
            "started_at": "2000-01-01T00:00:00+00:00",
            "updated_at": "2000-01-01T00:00:00+00:00",
        }
    }, job_file=job_file)
    task_file.write_text(__import__("json").dumps([{
        "id": "task-nonce", "status": "in_progress", "active_job_id": "job-nonce", "active_owner_nonce": "nonce-b",
        "created_at": "2000-01-01T00:00:00+00:00", "updated_at": "2000-01-01T00:00:00+00:00"
    }]), encoding="utf-8")

    result = bd.recover_orphaned_job(job_id, job_file=job_file, task_path=task_file)
    assert result["status"] == "recovered"
    assert result["task"]["status"] == "skipped_linkage_mismatch"
    tasks = __import__("json").loads(task_file.read_text(encoding="utf-8"))
    assert tasks[0]["status"] == "in_progress"


def test_recover_orphaned_job_interrupted_after_task_reconciliation_is_idempotent(tmp_path):
    """If task was reconciled but job finalize was interrupted, recovery completes safely."""
    job_file = _make_job_file(tmp_path)
    task_file = tmp_path / "tasks.json"
    bd.JOB_FILE = job_file

    job_id = "job-int2"
    owner = {"pid": 99999999, "proc_start": "1", "nonce": "nonce-int2"}
    # Intent persisted, task already reconciled, job not finalized.
    bd._save_jobs({
        job_id: {
            "id": job_id,
            "title": "t",
            "status": "running",
            "task_id": "task-int2",
            "owner": owner,
            "started_at": "2000-01-01T00:00:00+00:00",
            "updated_at": "2000-01-01T00:00:00+00:00",
            "recovery": {
                "state": "intent",
                "recovery_id": "rid-int2",
                "reason": "orphaned: owner process identity verified dead",
                "classification": "dead",
                "owner_snapshot": owner,
                "task_id": "task-int2",
                "started_at": "2000-01-01T00:00:00+00:00",
                "updated_at": "2000-01-01T00:00:00+00:00",
            },
        }
    }, job_file=job_file)
    task_file.write_text(__import__("json").dumps([{
        "id": "task-int2", "status": "blocked", "active_job_id": "job-int2", "active_owner_nonce": "nonce-int2",
        "recovery_reason": "orphaned: owner process identity verified dead; job=job-int2; recovery=rid-int2",
        "recovery_id": "rid-int2",
        "created_at": "2000-01-01T00:00:00+00:00", "updated_at": "2000-01-01T00:00:00+00:00"
    }]), encoding="utf-8")

    result = bd.recover_orphaned_job(job_id, job_file=job_file, task_path=task_file)
    assert result["status"] == "recovered"
    assert result["task"]["status"] == "already_reconciled"
    jobs = bd._load_jobs(job_file)
    assert jobs[job_id]["status"] == "failed"
    assert jobs[job_id]["recovery"]["state"] == "completed"


def test_worker_termination_systemexit_marks_failed_not_stale_running(tmp_path):
    title = _next_title("sysexit")
    job_file = _make_job_file(tmp_path)
    bd.JOB_FILE = job_file

    def boom(*args, **kwargs):
        raise SystemExit(2)

    with patch.object(bd, "run_development", side_effect=boom):
        job_id = bd.start_development(title, "desc", job_file=job_file)
        final = _wait_for_state(job_id, {bd.WORKER_FAILED})
        record = bd.get_job(job_id, job_file=job_file)

    assert final == bd.WORKER_FAILED
    assert record["status"] == "failed"
    assert bd.shutdown_workers(timeout_seconds=2) == 0


def test_dead_thread_and_missing_thread_ref_not_classified_live():
    title = _next_title("deadref")
    job_id = _next_title("job")
    # Dead thread (finished)
    t = threading.Thread(target=lambda: None)
    t.start()
    t.join(timeout=2)
    assert not t.is_alive()

    bd.register_worker(job_id, t, title, owner_nonce="n1")
    with bd.WORKER_REGISTRY_LOCK:
        bd.WORKER_REGISTRY[job_id]["state"] = bd.WORKER_RUNNING
        bd.WORKER_REGISTRY[job_id]["job_id"] = job_id

    try:
        job = {"id": job_id, "title": title, "status": "running", "owner": {"pid": os.getpid(), "proc_start": bd._proc_start_id(os.getpid()), "nonce": "n1"}}
        assert bd._classify_job_owner(job_id, job) != "live"

        # Missing thread ref
        with bd.WORKER_REGISTRY_LOCK:
            bd.WORKER_REGISTRY[job_id]["state"] = bd.WORKER_RUNNING
            bd.WORKER_REGISTRY[job_id]["thread"] = None
        assert bd._classify_job_owner(job_id, job) != "live"
    finally:
        with bd.WORKER_REGISTRY_LOCK:
            bd.WORKER_REGISTRY.pop(job_id, None)


def test_start_development_routes_dead_owner_through_recovery_protocol(tmp_path):
    """Verified-dead owner with linked in-progress task must be reconciled via recovery protocol."""
    job_file = _make_job_file(tmp_path)
    task_file = tmp_path / "tasks.json"
    bd.JOB_FILE = job_file

    stale_id = "dead-linked"
    owner = {"pid": 99999999, "proc_start": "1", "nonce": "deadnonce"}
    bd._save_jobs({
        stale_id: {
            "id": stale_id,
            "title": "dead-linked-title",
            "description": "desc",
            "status": "running",
            "task_id": "task-dead-linked",
            "owner": owner,
            "started_at": "2000-01-01T00:00:00+00:00",
            "updated_at": "2000-01-01T00:00:00+00:00",
        }
    }, job_file=job_file)
    task_file.write_text(__import__("json").dumps([{
        "id": "task-dead-linked", "status": "in_progress", "active_job_id": "dead-linked", "active_owner_nonce": "deadnonce",
        "created_at": "2000-01-01T00:00:00+00:00", "updated_at": "2000-01-01T00:00:00+00:00"
    }]), encoding="utf-8")

    # Monkeypatch default task file used by start_development/recovery path.
    old_task_file = bd.DEFAULT_TASK_FILE
    bd.DEFAULT_TASK_FILE = task_file
    try:
        with patch("automation.background_dev.plan_task", return_value=[]):
            with patch("automation.background_dev.add_task", return_value={"id": "new-task"}):
                with patch("automation.background_dev.update_task", return_value={"id": "new-task"}):
                    new_id = bd.start_development("dead-linked-title", "desc", job_file=job_file)
                    assert new_id != stale_id
                    assert bd.shutdown_workers(timeout_seconds=5) == 0
    finally:
        bd.DEFAULT_TASK_FILE = old_task_file

    jobs = bd._load_jobs(job_file)
    assert jobs[stale_id]["status"] == "failed"
    assert jobs[stale_id]["recovery"]["state"] == "completed"
    tasks = __import__("json").loads(task_file.read_text(encoding="utf-8"))
    assert tasks[0]["status"] == "blocked"
    assert tasks[0]["active_job_id"] == "dead-linked"
    assert tasks[0]["recovery_id"]
