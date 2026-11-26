"""Background development orchestrator for ASH.

Coordinates LLM providers, the task manager, code generator, test engine and
approval workflow to autonomously draft code proposals for a requested task.

Safety rules (honoured even in auto-approve mode):
  * Generated code is always written to ``automation/proposals/`` first.
  * Proposals are syntax-checked before any approval decision.
  * ``auto_approve`` only approves proposals that pass the syntax check.
  * Core modules are never modified directly (see automation.safety).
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


def _now():
    return datetime.now(timezone.utc).isoformat()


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


def _load_jobs(job_file=None):
    jf = Path(job_file) if job_file is not None else JOB_FILE
    with _task_file_lock(jf):
        if not jf.exists():
            return {}
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}


def _save_jobs(jobs, job_file=None):
    jf = Path(job_file) if job_file is not None else JOB_FILE
    with _task_file_lock(jf):
        jf.parent.mkdir(parents=True, exist_ok=True)
        temporary = jf.with_suffix(".tmp")
        temporary.write_text(json.dumps(jobs, indent=2), encoding="utf-8")
        temporary.replace(jf)


def _slugify(text):
    cleaned = "".join(
        char.lower() if char.isalnum() else "_" for char in (text or "")
    )
    cleaned = "_".join(part for part in cleaned.split("_") if part)
    return cleaned[:40] or "proposal"


def _job(job_id):
    with JOB_LOCK:
        jobs = _load_jobs()
        return jobs.get(job_id)


def list_jobs():
    with JOB_LOCK:
        return _load_jobs()


def get_job(job_id):
    return _job(job_id)


def _set_job(job_id, *, job_file=None, **fields):
    with JOB_LOCK:
        jobs = _load_jobs(job_file)
        job = jobs.setdefault(job_id, {})
        job.update(fields)
        job["updated_at"] = _now()
        _save_jobs(jobs, job_file)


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

    return _job(job_id)


def start_development(task_title, task_description="", **kwargs):
    """Start a development cycle in a background thread. Returns job_id.

    Duplicate requests for a task that is already running reuse the existing
    job instead of launching a second execution.
    """
    with JOB_LOCK:
        jobs = _load_jobs()
        for existing_id, existing_job in jobs.items():
            if (
                existing_job.get("title") == task_title
                and existing_job.get("status") == "running"
            ):
                return existing_id

        job_id = uuid.uuid4().hex[:8]
        jobs.setdefault(job_id, {
            "id": job_id,
            "title": task_title,
            "description": task_description,
            "status": "running",
            "started_at": _now(),
            "updated_at": _now(),
        })
        _save_jobs(jobs)

    # Capture the job file at thread-creation time so a long-lived daemon
    # thread always writes to the file that was active when start_development
    # was called, even if a later test or caller rebinds module JOB_FILE.
    job_file = JOB_FILE

    thread = threading.Thread(
        target=run_development,
        args=(task_title, task_description),
        kwargs={**kwargs, "job_id": job_id, "job_file": job_file},
        daemon=True,
    )
    thread.start()
    return job_id