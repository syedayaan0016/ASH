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
(``WORKER_REGISTRY_LOCK``).  Workers keep their terminal state in the
registry so callers can observe it; ``shutdown_workers()`` releases the
thread references.  An exception can never leave a worker permanently marked
``running``.

Lock ordering
-------------
``JOB_LOCK`` is acquired before the job-file lock for read-modify-write
updates.  ``WORKER_REGISTRY_LOCK`` is never held together with either of
those locks, and thread joins happen outside all locks, so lock-order
inversion and join-under-lock deadlocks cannot occur.
"""

import json
import threading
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
    list_tasks,
    update_task,
    _task_file_lock,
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

# Thread-safe worker registry.  Maps job_id -> {
#     "thread": threading.Thread,
#     "state": one of WORKER_STATES,
#     "title": str,
#     "started_at": str (ISO-8601),
#     "finished_at": str | None,
# }
WORKER_REGISTRY: dict[str, dict] = {}
WORKER_REGISTRY_LOCK = threading.Lock()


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


def _register_worker_unlocked(job_id, thread, title):
    WORKER_REGISTRY[job_id] = {
        "thread": thread,
        "state": WORKER_REGISTERED,
        "title": title,
        "started_at": _now(),
        "finished_at": None,
    }


def _set_worker_state_unlocked(job_id, state):
    if state not in WORKER_STATES:
        raise ValueError(f"Invalid worker state: {state!r}")
    entry = WORKER_REGISTRY[job_id]
    entry["state"] = state
    if state in (WORKER_COMPLETED, WORKER_FAILED):
        entry["finished_at"] = _now()


def _unregister_worker_unlocked(job_id):
    WORKER_REGISTRY.pop(job_id, None)


def _now():
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Public worker registry API
# ---------------------------------------------------------------------------
def register_worker(job_id, thread, title):
    """Register a worker thread before it starts executing.

    Returns the worker's lifecycle state.  Raises ValueError if the worker
    is already registered.
    """
    with WORKER_REGISTRY_LOCK:
        if _worker_registered_unlocked(job_id):
            raise ValueError(f"Worker {job_id} is already registered.")
        _register_worker_unlocked(job_id, thread, title)
    return WORKER_REGISTERED


def set_worker_state(job_id, state):
    """Transition a worker to a new lifecycle state.

    If the worker is not registered (e.g. already removed externally), this
    is a no-op rather than raising KeyError, so a worker thread that
    outlives its registry entry does not crash.
    """
    with WORKER_REGISTRY_LOCK:
        if job_id not in WORKER_REGISTRY:
            return
        _set_worker_state_unlocked(job_id, state)


def get_worker_state(job_id):
    """Return the lifecycle state of a worker, or None if unknown."""
    with WORKER_REGISTRY_LOCK:
        return _worker_state_unlocked(job_id)


def unregister_worker(job_id):
    """Remove a worker from the registry.  Safe to call multiple times."""
    with WORKER_REGISTRY_LOCK:
        _unregister_worker_unlocked(job_id)


def is_worker_registered(job_id):
    """Return True when a worker is currently registered."""
    with WORKER_REGISTRY_LOCK:
        return _worker_registered_unlocked(job_id)


def list_workers():
    """Return a snapshot of all workers and their lifecycle states."""
    with WORKER_REGISTRY_LOCK:
        return {
            job_id: {
                "state": entry["state"],
                "title": entry["title"],
                "started_at": entry["started_at"],
                "finished_at": entry["finished_at"],
                "thread_alive": entry["thread"].is_alive(),
            }
            for job_id, entry in WORKER_REGISTRY.items()
        }


def shutdown_workers(timeout_seconds=5):
    """Best-effort shutdown of all running workers.

    Worker threads are daemon threads and cannot be forcibly killed.
    This waits up to ``timeout_seconds`` for each live thread to finish,
    then drops its registry reference.  Returns the number of workers
    still alive after the timeout.
    """
    with WORKER_REGISTRY_LOCK:
        workers = list(WORKER_REGISTRY.items())

    still_alive = 0
    for job_id, entry in workers:
        thread = entry["thread"]
        if thread.is_alive():
            thread.join(timeout=timeout_seconds)
            if thread.is_alive():
                still_alive += 1
        with WORKER_REGISTRY_LOCK:
            _unregister_worker_unlocked(job_id)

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


def _set_job(job_id, *, job_file=None, **fields):
    jf = _job_path(job_file)
    # Hold the cross-process file lock across the whole read-modify-write so
    # another process cannot overwrite updates made between load and save.
    with JOB_LOCK, _task_file_lock(jf):
        jobs = _load_jobs_unlocked(jf)
        job = jobs.setdefault(job_id, {})
        job.update(fields)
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

    job = {
        "id": job_id,
        "task_id": task_id,
        "title": task_title,
        "description": task_description,
        "auto_approve": bool(auto_approve),
        "status": "running",
        "provider": provider,
        "steps": [],
        "started_at": _now(),
        "updated_at": _now(),
        "error": None,
    }
    _set_job(job_id, job_file=job_file, **job)

    try:
        update_task(task_id, "in_progress")
        steps = plan_task(task_title, task_description)
        steps = steps[:max(1, max_steps)]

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

        # Final task/job status.
        statuses = [s.get("status") for s in job["steps"]]
        if statuses and all(s in {"approved", "tested"} for s in statuses):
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


def start_development(task_title, task_description="", **kwargs):
    """Start a development cycle in a background thread. Returns job_id.

    Duplicate requests for a task that is already registered or running
    reuse the existing job instead of launching a second execution.

    Worker lifecycle: the job is registered (state ``registered``) before
    the thread starts, then transitioned to ``running`` once execution
    begins, and finally to ``completed`` or ``failed``.  An explicit
    ``job_file`` keyword is honoured so callers can isolate state files.
    """
    # Capture the job file at creation time so a long-lived daemon thread
    # always writes to the file that was active when start_development was
    # called, even if a later test or caller rebinds module JOB_FILE.
    job_file = _job_path(kwargs.pop("job_file", JOB_FILE))

    # Check for an existing worker with the same title that is registered
    # or running, to prevent duplicate registration and execution.
    with WORKER_REGISTRY_LOCK:
        for entry in WORKER_REGISTRY.values():
            if entry["title"] == task_title and entry["state"] in (
                WORKER_REGISTERED,
                WORKER_RUNNING,
            ):
                # Find the matching job_id by reverse lookup.
                for jid, e in WORKER_REGISTRY.items():
                    if e is entry:
                        return jid

    with JOB_LOCK, _task_file_lock(job_file):
        jobs = _load_jobs_unlocked(job_file)
        for existing_id, existing_job in jobs.items():
            if (
                existing_job.get("title") == task_title
                and existing_job.get("status") in ("running", "registered")
            ):
                return existing_id

        job_id = uuid.uuid4().hex[:8]
        jobs.setdefault(job_id, {
            "id": job_id,
            "title": task_title,
            "description": task_description,
            "status": WORKER_REGISTERED,
            "started_at": _now(),
            "updated_at": _now(),
        })
        _save_jobs_unlocked(jobs, job_file)

    thread = threading.Thread(
        target=_run_with_lifecycle,
        args=(task_title, task_description),
        kwargs={**kwargs, "job_id": job_id, "job_file": job_file},
        daemon=True,
    )

    try:
        # Register the worker *before* the thread starts executing.
        register_worker(job_id, thread, task_title)
        thread.start()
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