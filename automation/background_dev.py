"""Background development orchestrator for ASH.

Coordinates LLM providers, the task manager, code generator, test engine and
approval workflow to autonomously draft code proposals for a requested task.

Safety rules (honoured even in auto-approve mode):
  * Generated code is always written to ``automation/proposals/`` first.
  * Proposals are syntax-checked before any approval decision.
  * ``auto_approve`` only approves proposals that pass the syntax check.
  * Core modules are never modified directly (see automation.safety).

Thread lifecycle
----------------
Every background development run is tracked as a *worker* with an explicit
lifecycle state:

    registered  -> running  -> completed   (success)
                          -> failed        (exception)

State machine rules:

1. ``registered``   - Job record created and persisted, thread created but
                      not yet started. A worker is registered *before* it
                      starts executing.
2. ``running``      - The worker thread has begun execution. Transitioned to
                      only once execution actually begins.
3. ``completed``    - Execution finished successfully (all steps processed,
                      no uncaught exception).
4. ``failed``       - An exception occurred during execution.

Transitions are atomic with respect to the worker registry lock
(``WORKER_REGISTRY_LOCK``) and are checked against ``_VALID_TRANSITIONS``.
Workers keep their terminal state in the registry so callers can observe it.
A Thread reference is cleared only after a join confirms the thread has
actually exited (by a short-lived reaper or ``shutdown_workers()``); the
completion Event alone is never treated as proof of termination.  An
exception can never leave a worker permanently marked ``running``.

Lock ordering
-------------
``JOB_LOCK`` is acquired before the job-file lock for read-modify-write
updates.  ``WORKER_REGISTRY_LOCK`` is never held together with either of
those locks.  ``_WORKER_LIFECYCLE_LOCK`` is acquired before
``WORKER_REGISTRY_LOCK`` to make registration/start and shutdown atomic with
respect to one another.  Thread joins happen outside all locks, so lock-order
inversion and join-under-lock deadlocks cannot occur.
"""

import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import logging

from automation.ai_planner import plan_task, normalize_code
from automation.approval import decide_proposal
from automation.code_generator import create_proposal
from automation.llm_providers import chat as llm_chat, sanitize_error
from automation.safety import PROJECT_ROOT
from automation.task_manager import (
    add_task,
    heartbeat_task,
    update_task,
    _task_file_lock,
    TASK_FILE as DEFAULT_TASK_FILE,
    _load_tasks_unlocked,
    _save_tasks_unlocked,
)

logger = logging.getLogger("ash.background_dev")
from automation.test_engine import test_python_file

JOB_FILE = PROJECT_ROOT / "automation" / "state" / "dev_jobs.json"
JOB_LOCK = threading.Lock()
HEARTBEAT_INTERVAL_SECONDS = 120

# ---------------------------------------------------------------------------
# Worker lifecycle states
# ---------------------------------------------------------------------------
WORKER_REGISTERED = "registered"
WORKER_RUNNING = "running"
WORKER_COMPLETED = "completed"
WORKER_FAILED = "failed"

WORKER_STATES = frozenset({
    WORKER_REGISTERED,
    WORKER_RUNNING,
    WORKER_COMPLETED,
    WORKER_FAILED,
})

# Permitted lifecycle transitions.  Self-transitions are allowed so repeated
# status updates remain idempotent; terminal states never return to a live
# state.  REGISTERED -> FAILED covers a startup error before RUNNING is set.
_VALID_TRANSITIONS = {
    WORKER_REGISTERED: frozenset({WORKER_REGISTERED, WORKER_RUNNING, WORKER_FAILED}),
    WORKER_RUNNING: frozenset({WORKER_RUNNING, WORKER_COMPLETED, WORKER_FAILED}),
    WORKER_COMPLETED: frozenset({WORKER_COMPLETED}),
    WORKER_FAILED: frozenset({WORKER_FAILED}),
}

# Thread-safe worker registry.  Maps job_id -> {
#     "thread": threading.Thread,
#     "state": one of WORKER_STATES,
#     "title": str,
#     "started_at": str (ISO-8601),
#     "finished_at": str | None,
#     "done": threading.Event (work finished; NOT proof the thread exited),
#     "reaped": threading.Event (thread reference released after join),
# }
WORKER_REGISTRY: dict[str, dict] = {}
WORKER_REGISTRY_LOCK = threading.Lock()

# Serializes "register + start" against "shutdown begin/finish".  This lock is
# never held while joining a thread.  RLock keeps register_worker callable
# from inside the atomic start section.
_WORKER_LIFECYCLE_LOCK = threading.RLock()
# Shutdown is reference-counted: concurrent shutdown calls must not let the
# first one to finish reopen registration while another is still in progress.
# This counter is the single source of truth for "shutdown is active".
_WORKER_SHUTDOWN_SESSIONS = 0


# ---------------------------------------------------------------------------
# Process identity / ownership helpers
# ---------------------------------------------------------------------------
def _proc_start_id(pid):
    """Return a Linux /proc start-time identity for pid, or None."""
    try:
        stat_path = Path(f"/proc/{int(pid)}/stat")
        text = stat_path.read_text(encoding="utf-8", errors="replace")
        after = text.rsplit(") ", 1)[1]
        fields = after.split()
        # field 22 (1-based) => starttime; 0-based in fields after state is 19
        return str(fields[19])
    except Exception:
        return None


def _make_owner(owner_nonce=None):
    pid = os.getpid()
    return {
        "pid": pid,
        "proc_start": _proc_start_id(pid),
        "nonce": owner_nonce or uuid.uuid4().hex,
        "host": None,
        "created_at": _now(),
    }


def _owner_pid(owner):
    if not isinstance(owner, dict):
        return None
    pid = owner.get("pid")
    return pid if isinstance(pid, int) and pid > 0 else None


def _verify_process_identity(owner):
    """Classify OS-process identity evidence for owner.

    Returns one of: "same_process", "dead", "different_process", "unverifiable".
    This verifies process identity only; it does NOT verify owner nonce or
    task/job linkage.
    """
    pid = _owner_pid(owner)
    if pid is None:
        return "unverifiable"

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return "dead"
    except OSError:
        return "unverifiable"

    recorded = owner.get("proc_start") if isinstance(owner, dict) else None
    if recorded is None:
        return "unverifiable"
    current = _proc_start_id(pid)
    if current is None:
        return "unverifiable"
    return "same_process" if str(current) == str(recorded) else "different_process"


# ---------------------------------------------------------------------------
# Worker registry helpers
# ---------------------------------------------------------------------------
def _worker_state_unlocked(job_id):
    entry = WORKER_REGISTRY.get(job_id)
    if entry is None:
        return None
    return entry["state"]


def _worker_registered_unlocked(job_id):
    return job_id in WORKER_REGISTRY


def _register_worker_unlocked(job_id, thread, title, *, owner_nonce=None):
    WORKER_REGISTRY[job_id] = {
        "job_id": job_id,
        "thread": thread,
        "state": WORKER_REGISTERED,
        "title": title,
        "started_at": _now(),
        "finished_at": None,
        "done": threading.Event(),
        "reaped": threading.Event(),
        "owner_nonce": owner_nonce,
    }


def _release_thread_unlocked(job_id):
    """Release a worker's Thread reference only after it has terminated.

    ``is_alive()`` is the authoritative local check; the completion Event is
    deliberately *not* used as proof of termination because it is set from
    inside the worker's lifecycle wrapper while the thread is still running.
    Caller must hold ``WORKER_REGISTRY_LOCK``.
    """
    entry = WORKER_REGISTRY.get(job_id)
    if entry is None:
        return False
    thread = entry.get("thread")
    if thread is None:
        return False
    if thread.is_alive():
        return False
    entry["thread"] = None
    reaped = entry.get("reaped")
    if reaped is not None:
        reaped.set()
    return True


def _reap_worker(job_id, thread):
    """Join a worker thread, then release its registry reference."""
    # join() (with no timeout) is the confirmation of actual termination.
    thread.join()
    with WORKER_REGISTRY_LOCK:
        entry = WORKER_REGISTRY.get(job_id)
        if entry is not None and entry.get("state") in (WORKER_REGISTERED, WORKER_RUNNING):
            # Worker exited without a clean terminal transition (e.g. BaseException
            # outside wrapper or abrupt termination). Correct stale state.
            try:
                _set_worker_state_unlocked(job_id, WORKER_FAILED)
            except Exception:
                pass
        _release_thread_unlocked(job_id)


def _set_worker_state_unlocked(job_id, state):
    if state not in WORKER_STATES:
        raise ValueError(f"Invalid worker state: {state!r}")
    entry = WORKER_REGISTRY[job_id]
    current = entry["state"]
    if state not in _VALID_TRANSITIONS.get(current, ()):
        # Reject defensively: a daemon worker must not crash because of a
        # stale or duplicate terminal update.
        logger.warning(
            "Rejecting invalid worker transition %s -> %s for %s",
            current, state, job_id,
        )
        return False
    entry["state"] = state
    if state in (WORKER_COMPLETED, WORKER_FAILED):
        entry["finished_at"] = _now()
        # Signal that the work is finished.  The Thread reference stays in
        # place until a join confirms the thread has actually exited; the
        # per-worker reaper (or shutdown_workers) performs that release.
        entry["done"].set()
    return True


def _unregister_worker_unlocked(job_id):
    WORKER_REGISTRY.pop(job_id, None)


def _now():
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Public worker registry API
# ---------------------------------------------------------------------------
def register_worker(job_id, thread, title, *, owner_nonce=None):
    """Register a worker thread before it starts executing.

    Returns the worker's lifecycle state.  Raises ValueError if the worker
    is already registered.
    """
    with _WORKER_LIFECYCLE_LOCK, WORKER_REGISTRY_LOCK:
        if _WORKER_SHUTDOWN_SESSIONS:
            raise RuntimeError("Cannot register a worker while shutdown is in progress.")
        if _worker_registered_unlocked(job_id):
            raise ValueError(f"Worker {job_id} is already registered.")
        _register_worker_unlocked(job_id, thread, title, owner_nonce=owner_nonce)
    return WORKER_REGISTERED


def _start_worker(job_id, thread, title, *, owner_nonce=None):
    """Register and start a worker as one unit with respect to shutdown.

    Holding the lifecycle lock across registration and ``thread.start()``
    guarantees a concurrent ``shutdown_workers()`` cannot observe a half-started
    worker and unregister it.  No join happens under this lock.
    """
    with _WORKER_LIFECYCLE_LOCK:
        if _WORKER_SHUTDOWN_SESSIONS:
            raise RuntimeError("Cannot start a worker while shutdown is in progress.")
        register_worker(job_id, thread, title, owner_nonce=owner_nonce)
        thread.start()
        reaper = threading.Thread(
            target=_reap_worker,
            args=(job_id, thread),
            name=f"ash-reaper-{job_id}",
            daemon=True,
        )
        reaper.start()


def set_worker_state(job_id, state):
    """Transition a worker to a new lifecycle state.

    If the worker is not registered (e.g. already removed externally), this
    is a no-op rather than raising KeyError, so a worker thread that
    outlives its registry entry does not crash.
    """
    with WORKER_REGISTRY_LOCK:
        if job_id not in WORKER_REGISTRY:
            return False
        return _set_worker_state_unlocked(job_id, state)


def get_worker_state(job_id):
    """Return the lifecycle state of a worker, or None if unknown."""
    with WORKER_REGISTRY_LOCK:
        return _worker_state_unlocked(job_id)


def unregister_worker(job_id):
    """Remove a terminal or non-live worker record.

    A running worker with a live thread cannot be removed by ordinary
    cleanup; this prevents a live worker from losing its registry entry.
    """
    with WORKER_REGISTRY_LOCK:
        entry = WORKER_REGISTRY.get(job_id)
        if entry is None:
            return
        thread = entry.get("thread")
        if thread is not None and thread.is_alive():
            return
        if entry.get("state") == WORKER_RUNNING:
            return
        _unregister_worker_unlocked(job_id)


def is_worker_registered(job_id):
    """Return True when a worker is currently registered."""
    with WORKER_REGISTRY_LOCK:
        return _worker_registered_unlocked(job_id)


def list_workers():
    """Return a snapshot of all workers and their lifecycle states."""
    with WORKER_REGISTRY_LOCK:
        # Opportunistic, non-blocking cleanup for terminal workers that were
        # registered directly (without _start_worker's reaper).
        for jid, entry in WORKER_REGISTRY.items():
            if entry["state"] in (WORKER_COMPLETED, WORKER_FAILED):
                _release_thread_unlocked(jid)
        return {
            job_id: {
                "state": entry["state"],
                "title": entry["title"],
                "started_at": entry["started_at"],
                "finished_at": entry["finished_at"],
                "thread_alive": bool(entry.get("thread") is not None and entry["thread"].is_alive()),
            }
            for job_id, entry in WORKER_REGISTRY.items()
        }


def shutdown_workers(timeout_seconds=5):
    """Best-effort shutdown of all running workers.

    Worker threads are daemon threads and cannot be forcibly killed.
    ``timeout_seconds`` is one overall wall-clock budget for the entire call,
    not a per-worker timeout: waiting for the registration/start boundary and
    every join are capped by the time remaining in that budget.  Concurrent
    shutdown calls are reference-counted, so registration stays blocked until
    the last one finishes.  Returns the number of workers still alive when the
    budget is exhausted; those workers remain registered so they stay
    observable.
    """
    global _WORKER_SHUTDOWN_SESSIONS

    # One deadline for the whole call, including any time spent waiting for
    # the registration/start boundary.  A worker that consumes the budget
    # leaves no extra time for the workers that follow it.
    deadline = time.monotonic() + max(0.0, timeout_seconds)

    # Wait for the boundary within the same budget.  Without a bounded acquire
    # a busy start/shutdown could consume the entire timeout before any join
    # begins, letting the full call run longer than requested.
    if not _WORKER_LIFECYCLE_LOCK.acquire(
        timeout=max(0.0, deadline - time.monotonic())
    ):
        # The boundary stayed busy for the whole budget.  It cannot be closed
        # safely, so report the currently live workers without joining them.
        with WORKER_REGISTRY_LOCK:
            workers = list(WORKER_REGISTRY.items())
        return sum(
            1 for _, entry in workers
            if entry.get("thread") is not None and entry["thread"].is_alive()
        )

    # Close the registration/start boundary, snapshot workers, then release
    # all locks before joining threads.
    _WORKER_SHUTDOWN_SESSIONS += 1
    try:
        with WORKER_REGISTRY_LOCK:
            workers = list(WORKER_REGISTRY.items())
    finally:
        _WORKER_LIFECYCLE_LOCK.release()

    still_alive = 0
    try:
        for job_id, entry in workers:
            thread = entry.get("thread")
            if thread is not None and thread.is_alive():
                remaining = max(0.0, deadline - time.monotonic())
                thread.join(timeout=remaining)
                if thread.is_alive():
                    still_alive += 1
                    # Keep the live worker registered.
                    continue
            # join() confirmed termination (or the thread was absent).
            with _WORKER_LIFECYCLE_LOCK, WORKER_REGISTRY_LOCK:
                current = WORKER_REGISTRY.get(job_id)
                if current is None:
                    continue
                if current["state"] == WORKER_REGISTERED:
                    thread = current.get("thread")
                    # Never-started pre-start claim is owned by start path.
                    if thread is not None and isinstance(thread, threading.Thread) and getattr(thread, "ident", None) is None:
                        continue
                    # Started-but-stale registered entry: correct it.
                    if thread is None or (isinstance(thread, threading.Thread) and not thread.is_alive()):
                        try:
                            _set_worker_state_unlocked(job_id, WORKER_FAILED)
                        except Exception:
                            pass
                    else:
                        continue
                if current.get("state") in (WORKER_RUNNING,):
                    thread = current.get("thread")
                    if thread is None or (isinstance(thread, threading.Thread) and not thread.is_alive()):
                        try:
                            _set_worker_state_unlocked(job_id, WORKER_FAILED)
                        except Exception:
                            pass
                if _release_thread_unlocked(job_id) or current.get("thread") is None:
                    _unregister_worker_unlocked(job_id)
    finally:
        # Only the last active shutdown may reopen registration.  Clearing the
        # flag in the first finishing call would admit new workers while a
        # concurrent shutdown is still joining.
        with _WORKER_LIFECYCLE_LOCK:
            _WORKER_SHUTDOWN_SESSIONS -= 1

    return still_alive


@contextmanager
def _heartbeat_during(task_id, interval=HEARTBEAT_INTERVAL_SECONDS):
    """Refresh a task heartbeat while a long-running step is in progress."""
    stop = threading.Event()

    def loop():
        while not stop.wait(interval):
            heartbeat_task(task_id)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1)


def _job_path(job_file=None):
    """Resolve the job file for an operation (explicit path wins)."""
    return Path(job_file) if job_file is not None else JOB_FILE


def _load_jobs_unlocked(jf):
    if not jf.exists():
        return {}
    try:
        data = json.loads(jf.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_jobs_unlocked(jobs, jf):
    jf.parent.mkdir(parents=True, exist_ok=True)
    temporary = jf.with_suffix(".tmp")
    temporary.write_text(json.dumps(jobs, indent=2), encoding="utf-8")
    temporary.replace(jf)


def _load_jobs(job_file=None):
    jf = _job_path(job_file)
    with _task_file_lock(jf):
        return _load_jobs_unlocked(jf)


def _save_jobs(jobs, job_file=None):
    jf = _job_path(job_file)
    with _task_file_lock(jf):
        _save_jobs_unlocked(jobs, jf)


def _slugify(text):
    cleaned = "".join(
        char.lower() if char.isalnum() else "_" for char in (text or "")
    )
    cleaned = "_".join(part for part in cleaned.split("_") if part)
    return cleaned[:40] or "proposal"


def _job(job_id, job_file=None):
    with JOB_LOCK:
        return _load_jobs(job_file).get(job_id)


def list_jobs(job_file=None):
    with JOB_LOCK:
        return _load_jobs(job_file)


def get_job(job_id, job_file=None):
    return _job(job_id, job_file)


def desired_status_report(job_file=None):
    """Read-only list of jobs whose actual and desired statuses diverge."""
    jobs = _load_jobs(job_file)
    divergences = []
    for job_id, job in jobs.items():
        actual = job.get("status")
        desired = job.get("desired_status", actual)
        if actual != desired:
            divergences.append({
                "id": job_id,
                "actual": actual,
                "desired": desired,
            })
    return divergences


def _set_job(job_id, *, job_file=None, **fields):
    jf = _job_path(job_file)
    # Hold the cross-process file lock across the whole read-modify-write so
    # another process cannot overwrite updates made between load and save.
    with JOB_LOCK, _task_file_lock(jf):
        jobs = _load_jobs_unlocked(jf)
        job = jobs.setdefault(job_id, {})
        job.update(fields)
        if "status" in fields:
            job["desired_status"] = fields["status"]
        job["updated_at"] = _now()
        _save_jobs_unlocked(jobs, jf)


def _codegen_prompt(step):
    return (
        "Write a complete Python module implementing the following task.\n"
        f"Title: {step.get('title', '')}\n"
        f"Description: {step.get('description', '')}\n\n"
        "Rules:\n"
        "- Return Python source code only. No markdown, no prose.\n"
        "- Do not read, write or expose .env, credentials or personal data.\n"
        "- Keep the module self-contained and importable.\n"
        "- Include a short docstring and type hints where helpful.\n"
        "- Do not execute anything at import time.\n"
    )


def run_development(task_title, task_description="", *, auto_approve=False,
                    max_steps=6, provider=None, job_id=None, job_file=None):
    """Run a full development cycle synchronously. Returns the job record."""
    job_file = job_file or JOB_FILE
    if not job_id:
        job_id = uuid.uuid4().hex[:8]

    task = add_task(task_title, task_description)
    task_id = task["id"]

    owner = _make_owner()
    job = {
        "id": job_id,
        "task_id": task_id,
        "title": task_title,
        "description": task_description,
        "auto_approve": bool(auto_approve),
        "status": "running",
        "desired_status": "running",
        "provider": provider,
        "steps": [],
        "started_at": _now(),
        "updated_at": _now(),
        "error": None,
        "owner": owner,
        "pid": owner.get("pid"),
    }
    _set_job(job_id, job_file=job_file, **job)

    try:
        owner_nonce = None
        existing_job = _job(job_id, job_file)
        if isinstance(existing_job, dict):
            owner = existing_job.get("owner")
            if isinstance(owner, dict):
                owner_nonce = owner.get("nonce")
        update_task(task_id, "in_progress", active_job_id=job_id, active_owner_nonce=owner_nonce)
        planned = plan_task(task_title, task_description)
        if not isinstance(planned, (list, tuple)):
            raise ValueError("Development plan must be a list of steps.")
        steps = list(planned)[:max(1, max_steps)]

        _set_job(job_id, job_file=job_file, plan=steps)

        for index, step in enumerate(steps, start=1):
            step_record = {
                "index": index,
                "title": step.get("title", f"Step {index}"),
                "status": "running",
                "proposal": None,
                "test": None,
            }
            job["steps"].append(step_record)
            _set_job(job_id, job_file=job_file, steps=job["steps"])

            try:
                heartbeat_task(task_id)
                with _heartbeat_during(task_id):
                    code = llm_chat(
                        [
                            {
                                "role": "system",
                                "content": (
                                    "You are ASH's code generator. Produce safe, "
                                    "correct, well-documented Python."
                                ),
                            },
                            {"role": "user", "content": _codegen_prompt(step)},
                        ],
                        provider=provider,
                    )
                code = normalize_code(code)

                if not code.strip():
                    raise RuntimeError("Provider returned empty code.")

                filename = step.get("filename")
                if not isinstance(filename, str) or not filename.strip():
                    filename = (
                        f"automation/proposals/"
                        f"{_slugify(step.get('title', 'proposal'))}_"
                        f"{uuid.uuid4().hex[:8]}.py"
                    )

                proposal = create_proposal(filename, code)
                test_result = test_python_file(proposal["path"])

                heartbeat_task(task_id)
                step_record["proposal"] = proposal["path"]
                step_record["test"] = test_result
                step_record["status"] = "tested"

                proposal_path = proposal["path"]
                if test_result.get("passed"):
                    if auto_approve:
                        try:
                            decide_proposal(proposal_path, "approved")
                            update_task(task_id, "approved", proposal_path=proposal_path)
                            step_record["status"] = "approved"
                        except Exception as error:  # noqa: BLE001
                            step_record["status"] = "awaiting_approval"
                            step_record["approval_error"] = sanitize_error(error)
                            update_task(task_id, "awaiting_approval", proposal_path=proposal_path)
                    else:
                        update_task(task_id, "awaiting_approval", proposal_path=proposal_path)
                        step_record["status"] = "awaiting_approval"
                else:
                    update_task(task_id, "blocked", proposal_path=proposal_path)
                    step_record["status"] = "blocked"

            except Exception as error:  # noqa: BLE001 - record and continue
                step_record["status"] = "failed"
                step_record["error"] = sanitize_error(error)
                logger.warning("Development step failed: %s", sanitize_error(error))

            _set_job(job_id, job_file=job_file, steps=job["steps"])

        # Final task/job status.  Keep the task and the job from contradicting
        # each other: whenever the job is completed, the task is completed too.
        statuses = [s.get("status") for s in job["steps"]]
        if not steps:
            # A valid empty plan means there was nothing to implement. Treat it
            # as a successful no-op and close out both records consistently.
            try:
                update_task(task_id, "completed")
            except ValueError:
                pass
            final_status = "completed"
        elif statuses and all(s in {"approved", "tested"} for s in statuses):
            try:
                update_task(task_id, "completed")
            except ValueError:
                pass
            final_status = "completed"
        elif any(s in {"blocked", "failed"} for s in statuses):
            try:
                update_task(task_id, "blocked")
            except ValueError:
                pass
            final_status = "failed" if any(s == "failed" for s in statuses) else "blocked"
        elif any(s == "awaiting_approval" for s in statuses):
            final_status = "awaiting_approval"
        else:
            try:
                update_task(task_id, "completed")
            except ValueError:
                pass
            final_status = "completed"

        _set_job(job_id, job_file=job_file, status=final_status)

    except Exception as error:  # noqa: BLE001
        sanitized = sanitize_error(error)
        _set_job(job_id, job_file=job_file, status="failed", error=sanitized)
        try:
            update_task(task_id, "blocked")
        except ValueError:
            pass
        logger.warning("Development run failed: %s", sanitized)

    return _job(job_id, job_file)


def _parse_job_timestamp(value):
    """Parse an ISO-8601 timestamp from a job record, or return None."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _registry_entry_is_live_unlocked(entry, *, owner_nonce=None):
    """Return True only for a verified-live in-process worker claim.

    - Missing thread reference is never live.
    - Dead thread is never live.
    - Owner nonce mismatch is never live.
    - Missing owner nonce when one is expected is not verified-live.
    """
    if entry is None:
        return False
    state = entry.get("state")
    if state not in (WORKER_REGISTERED, WORKER_RUNNING):
        return False

    entry_nonce = entry.get("owner_nonce")
    if owner_nonce:
        if not entry_nonce or entry_nonce != owner_nonce:
            return False
    elif owner_nonce is None and entry_nonce is not None:
        # Caller did not provide nonce; do not treat as verified live when
        # entry is nonce-scoped.
        pass

    thread = entry.get("thread")
    if thread is None or not isinstance(thread, threading.Thread):
        # Missing thread reference: cannot be treated as live.
        if state == WORKER_RUNNING:
            try:
                _set_worker_state_unlocked(entry.get("job_id") or "", WORKER_FAILED)
            except Exception:
                pass
        return False

    if thread.is_alive():
        # If nonce was required we already checked it. If caller gave no nonce,
        # only accept a non-nonce legacy entry as live.
        if owner_nonce is None and entry_nonce is not None:
            return False
        return True

    # Thread exists but is not alive.
    if state == WORKER_REGISTERED and getattr(thread, "ident", None) is None:
        # Pre-start window: thread object exists but has not started yet.
        if owner_nonce is None and entry_nonce is not None:
            return False
        return True

    # Dead/finished thread with non-terminal registry state: stale.
    if state in (WORKER_RUNNING, WORKER_REGISTERED):
        try:
            _set_worker_state_unlocked(entry.get("job_id") or "", WORKER_FAILED)
        except Exception:
            pass
    return False


def _classify_job_owner(existing_id, existing_job):
    """Classify ownership of a running/registered job record.

    Returns one of:
      - "live"    : verified live owner/claim (do not duplicate or recover)
      - "dead"    : owner identity verified dead/reused (eligible for recovery)
      - "unknown" : ownership cannot be proven (no automatic recovery)

    Separation of concerns:
      - process identity verification: _verify_process_identity(owner)
      - owner nonce / claim token: in-process registry owner_nonce match
      - task/job linkage: handled separately during task reconciliation
    """
    owner = existing_job.get("owner") if isinstance(existing_job.get("owner"), dict) else None
    owner_nonce = owner.get("nonce") if owner else None

    with WORKER_REGISTRY_LOCK:
        entry = WORKER_REGISTRY.get(existing_id)
        if entry is not None:
            # Ensure job_id is present for stale-state correction.
            entry.setdefault("job_id", existing_id)
            if _registry_entry_is_live_unlocked(entry, owner_nonce=owner_nonce):
                return "live"
            # If entry exists but is not live, fall through to owner identity.

    if owner is None:
        # Legacy record without owner metadata: ownership is UNKNOWN.
        # Timestamp age is intentionally not used as automatic recovery proof.
        return "unknown"

    identity = _verify_process_identity(owner)
    if identity == "same_process":
        # Same OS process identity but no verified live in-process claim.
        # Without a live registry claim this is not a verified live worker.
        # Treat as unknown to avoid unsafe auto-recovery on ambiguous state.
        return "unknown"
    if identity in ("dead", "different_process"):
        return "dead"
    return "unknown"


def recover_orphaned_job(job_id, *, job_file=None, task_path=None, allow_unknown_owner=False, reason=None):
    """Explicitly recover an orphaned job and reconcile its linked task.

    Safety rules:
    - Never recovers a LIVE owner.
    - UNKNOWN ownership is not recovered unless allow_unknown_owner is True.
    - Task mutation requires exact task/job linkage (task_id + active_job_id +
      active_owner_nonce) and task status in_progress.
    - Idempotent: repeated calls return a stable outcome.
    """
    jf = _job_path(job_file)
    task_path = Path(task_path) if task_path is not None else DEFAULT_TASK_FILE
    recovery_id = uuid.uuid4().hex

    with JOB_LOCK, _task_file_lock(jf):
        jobs = _load_jobs_unlocked(jf)
        job = jobs.get(job_id)
        if not isinstance(job, dict):
            return {"status": "missing_job"}
        if job.get("status") not in ("running", "registered"):
            return {"status": "not_orphan_candidate", "job_status": job.get("status")}

        classification = _classify_job_owner(job_id, job)
        if classification == "live":
            return {"status": "skipped_live_owner"}
        if classification == "unknown" and not allow_unknown_owner:
            return {"status": "skipped_unknown_ownership"}

        existing_recovery = job.get("recovery") if isinstance(job.get("recovery"), dict) else {}
        if existing_recovery.get("state") == "completed":
            return {"status": "already_recovered", "recovery_id": existing_recovery.get("recovery_id")}

        recovery_id = existing_recovery.get("recovery_id") or recovery_id
        owner = job.get("owner") if isinstance(job.get("owner"), dict) else None
        recovery_reason = reason or (
            "orphaned: owner process identity verified dead"
            if classification == "dead"
            else "orphaned: explicit recovery for unknown ownership"
        )
        # Durable intent / CAS marker.
        job["recovery"] = {
            "state": "intent",
            "recovery_id": recovery_id,
            "reason": recovery_reason,
            "classification": classification,
            "owner_snapshot": dict(owner) if owner else None,
            "task_id": job.get("task_id"),
            "started_at": existing_recovery.get("started_at") or _now(),
            "updated_at": _now(),
        }
        jobs[job_id] = job
        _save_jobs_unlocked(jobs, jf)

    # Task reconciliation outside job-file lock (separate file lock).
    task_result = {"status": "skipped_no_linkage"}
    task_id = job.get("task_id")
    owner_nonce = owner.get("nonce") if owner else None
    if isinstance(task_id, str) and task_id and owner_nonce:
        with _task_file_lock(task_path):
            tasks = _load_tasks_unlocked(task_path)
            for task in tasks:
                if task.get("id") != task_id:
                    continue
                if task.get("status") != "in_progress":
                    if task.get("status") == "blocked" and task.get("recovery_id") == recovery_id:
                        task_result = {"status": "already_reconciled", "task_id": task_id}
                    else:
                        task_result = {"status": "skipped_task_status", "task_id": task_id, "task_status": task.get("status")}
                    break
                if task.get("active_job_id") != job_id or task.get("active_owner_nonce") != owner_nonce:
                    task_result = {"status": "skipped_linkage_mismatch", "task_id": task_id}
                    break
                task["status"] = "blocked"
                task["updated_at"] = _now()
                task["recovery_reason"] = f"{recovery_reason}; job={job_id}; recovery={recovery_id}"
                task["recovery_id"] = recovery_id
                _save_tasks_unlocked(tasks, task_path)
                task_result = {"status": "reconciled", "task_id": task_id}
                break
            else:
                task_result = {"status": "skipped_task_missing", "task_id": task_id}

    with JOB_LOCK, _task_file_lock(jf):
        jobs = _load_jobs_unlocked(jf)
        job = jobs.get(job_id)
        if not isinstance(job, dict):
            return {"status": "missing_job_after_reconcile", "task": task_result}
        # CAS: only finalize if this is the same recovery intent.
        recovery = job.get("recovery") if isinstance(job.get("recovery"), dict) else {}
        if recovery.get("recovery_id") != recovery_id:
            return {"status": "skipped_recovery_cas_mismatch", "task": task_result}
        job["status"] = "failed"
        job["error"] = recovery_reason
        job["updated_at"] = _now()
        job["recovery"] = {**recovery, "state": "completed", "task_result": task_result, "completed_at": _now()}
        jobs[job_id] = job
        _save_jobs_unlocked(jobs, jf)

    return {"status": "recovered", "job_id": job_id, "task": task_result, "recovery_id": recovery_id, "classification": classification}


def start_development(task_title, task_description="", **kwargs):
    """Start a development cycle in a background thread. Returns job_id.

    Duplicate requests for a task that is already registered or running
    reuse the existing job instead of launching a second execution.

    Ownership/liveness rules:
    - in-process active registry claim => live
    - verified same OS process identity for owner => live
    - verified dead/different process identity => dead (recoverable)
    - unverifiable or legacy ownership => unknown (no automatic recovery)

    Unknown ownership does not block by silent duplicate start; callers get an
    explicit error so recovery can be handled by an explicit policy/action.
    """
    job_file = _job_path(kwargs.pop("job_file", JOB_FILE))
    owner_nonce = uuid.uuid4().hex
    owner = _make_owner(owner_nonce)

    # Hold lifecycle lock across claim+register+start to close the
    # placeholder-write -> worker-registration window.
    with _WORKER_LIFECYCLE_LOCK:
        if _WORKER_SHUTDOWN_SESSIONS:
            raise RuntimeError("Cannot start a worker while shutdown is in progress.")

        # In-process duplicate guard.
        with WORKER_REGISTRY_LOCK:
            for jid, entry in WORKER_REGISTRY.items():
                if entry.get("title") != task_title:
                    continue
                entry.setdefault("job_id", jid)
                if _registry_entry_is_live_unlocked(entry, owner_nonce=entry.get("owner_nonce")):
                    return jid

        while True:
            dead_candidate = None
            with JOB_LOCK, _task_file_lock(job_file):
                jobs = _load_jobs_unlocked(job_file)
                for existing_id, existing_job in jobs.items():
                    if (
                        existing_job.get("title") == task_title
                        and existing_job.get("status") in ("running", "registered")
                    ):
                        classification = _classify_job_owner(existing_id, existing_job)
                        if classification == "live":
                            return existing_id
                        if classification == "unknown":
                            raise RuntimeError(
                                f"Active job {existing_id} has unknown ownership; explicit recovery required"
                            )
                        dead_candidate = existing_id
                        break
            if dead_candidate is None:
                break
            # Route verified-dead handling through durable recovery protocol
            # (outside JOB_LOCK; recover_orphaned_job takes its own locks).
            recover_orphaned_job(dead_candidate, job_file=job_file, task_path=DEFAULT_TASK_FILE)

        with JOB_LOCK, _task_file_lock(job_file):
            jobs = _load_jobs_unlocked(job_file)
            # Re-check under lock before claiming.
            for existing_id, existing_job in jobs.items():
                if (
                    existing_job.get("title") == task_title
                    and existing_job.get("status") in ("running", "registered")
                ):
                    classification = _classify_job_owner(existing_id, existing_job)
                    if classification == "live":
                        return existing_id
                    if classification == "unknown":
                        raise RuntimeError(
                            f"Active job {existing_id} has unknown ownership; explicit recovery required"
                        )
                    raise RuntimeError(
                        f"Active job {existing_id} remains unrecovered after recovery attempt"
                    )

            job_id = uuid.uuid4().hex[:8]
            jobs[job_id] = {
                "id": job_id,
                "title": task_title,
                "description": task_description,
                "status": WORKER_REGISTERED,
                "started_at": _now(),
                "updated_at": _now(),
                "owner": owner,
                "pid": owner["pid"],  # compatibility/debug field
            }
            _save_jobs_unlocked(jobs, job_file)

        thread = threading.Thread(
            target=_run_with_lifecycle,
            args=(task_title, task_description),
            kwargs={**kwargs, "job_id": job_id, "job_file": job_file},
            daemon=True,
        )

        try:
            _start_worker(job_id, thread, task_title, owner_nonce=owner_nonce)
        except Exception as error:  # noqa: BLE001
            unregister_worker(job_id)
            try:
                _set_job(job_id, job_file=job_file, status=WORKER_FAILED,
                         error=sanitize_error(error))
            except Exception:  # noqa: BLE001
                pass
            raise
        return job_id


def _run_with_lifecycle(task_title, task_description="", *,
                        auto_approve=False, max_steps=6, provider=None,
                        job_id=None, job_file=None):
    """Thread target wrapper that manages worker lifecycle state.

    Transitions the worker from ``registered`` to ``running`` when execution
    begins, then to ``completed`` on success or ``failed`` on exception.
    Workers keep their terminal state in the registry until
    ``shutdown_workers()`` releases the thread reference.
    """
    try:
        set_worker_state(job_id, WORKER_RUNNING)
        _set_job(job_id, job_file=job_file, status=WORKER_RUNNING)
        result = run_development(
            task_title, task_description,
            auto_approve=auto_approve,
            max_steps=max_steps,
            provider=provider,
            job_id=job_id,
            job_file=job_file,
        )
        # Use the captured job file so a later JOB_FILE rebinding cannot
        # hide the final status recorded by run_development.
        job_record = _job(job_id, job_file) if job_id else None
        final_status = job_record.get("status") if job_record else None
        if final_status == "failed":
            set_worker_state(job_id, WORKER_FAILED)
        else:
            set_worker_state(job_id, WORKER_COMPLETED)
        return result
    except Exception as error:  # noqa: BLE001
        sanitized = sanitize_error(error)
        set_worker_state(job_id, WORKER_FAILED)
        try:
            _set_job(job_id, job_file=job_file, status="failed",
                     error=sanitized)
        except Exception:  # noqa: BLE001 - preserve the worker failure state
            pass
        logger.warning("Background worker %s failed: %s", job_id, sanitized)
        # There is no caller to re-raise into: this is a daemon thread. The
        # failure is recorded in both the registry and the job file.
        return None
    except BaseException as error:
        sanitized = sanitize_error(error)
        set_worker_state(job_id, WORKER_FAILED)
        try:
            _set_job(job_id, job_file=job_file, status="failed",
                     error=sanitized)
        except Exception:  # noqa: BLE001 - preserve the worker failure state
            pass
        logger.warning("Background worker %s terminated: %s", job_id, sanitized)
        # This is a daemon thread with no caller to notify. Keep termination
        # contained here; the persisted failure and terminal registry state
        # are the worker's observable outcome.
        return None
