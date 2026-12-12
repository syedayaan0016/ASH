"""Multi-agent orchestration: plan, draft in parallel, review, test.

This sits beside the hardened background worker lifecycle instead of
replacing it. Every side effect still goes through the existing safe path:
tasks via ``task_manager``, code via ``code_generator.create_proposal``,
syntax via ``test_engine`` and human approval via ``coordinator``.

Defaults are conservative for this device: one drafting worker unless
``ASH_ORCHESTRATOR_WORKERS`` says otherwise (capped at 3), and no extra
reviewer model call unless ``ASH_ORCHESTRATOR_REVIEW=1``.
"""

import logging
import os
from concurrent.futures import ThreadPoolExecutor

from automation.agents import CODER, REVIEWER, role_messages
from automation.ai_planner import plan_task
from automation.coordinator import create_development_task, prepare_code_change
from automation.llm_providers import chat as _llm_chat
from automation.llm_providers import extract_json, normalize_code, sanitize_error
from automation import safety
from automation.task_manager import update_task
from automation.test_engine import test_python_file

logger = logging.getLogger("ash.orchestrator")

MAX_WORKERS = 3


def _workers_default():
    try:
        requested = int(os.getenv("ASH_ORCHESTRATOR_WORKERS", "1"))
    except ValueError:
        requested = 1
    return max(1, min(requested, MAX_WORKERS))


def _review_enabled():
    return os.getenv("ASH_ORCHESTRATOR_REVIEW", "0").strip().lower() in (
        "1", "true", "yes", "on",
    )


def _draft_prompt(step):
    return (
        "Draft a Python code proposal for this step.\n"
        f"Step: {step.get('title', '')}\n"
        f"Details: {step.get('description', '')}\n\n"
        "Return Python source code only. No markdown, no prose. "
        "Do not access credentials, environment files or personal data."
    )


def _default_drafter(step, provider):
    reply = _llm_chat(role_messages(CODER, _draft_prompt(step)), provider=provider)
    return normalize_code(reply)


def _default_reviewer(step, code, provider):
    prompt = (
        "Review this proposed Python code for correctness and security.\n"
        f"Step: {step.get('title', '')}\n\n"
        f"```python\n{code[:12000]}\n```"
    )
    reply = _llm_chat(role_messages(REVIEWER, prompt), provider=provider)
    verdict = extract_json(reply)
    if not isinstance(verdict, dict) or "approved" not in verdict:
        # Never let a malformed reviewer reply silently pass as a clean
        # review: keep the human gate, but mark the review as skipped.
        return {
            "approved": True,
            "notes": "reviewer reply was not JSON; review skipped",
            "skipped": True,
        }
    return {
        "approved": bool(verdict.get("approved")),
        "notes": str(verdict.get("notes") or "")[:500],
    }


def draft_steps(steps, *, drafter=None, provider=None, workers=None):
    """Draft code for every step, bounded and order-preserving.

    Failures are recorded per step instead of aborting the whole batch.
    """
    drafter = drafter or _default_drafter
    workers = _workers_default() if workers is None else max(1, min(int(workers), MAX_WORKERS))
    results = [None] * len(steps)

    def run(index, step):
        try:
            code = drafter(step, provider)
            if not isinstance(code, str) or not code.strip():
                raise RuntimeError("Drafter returned empty code.")
            return index, {"index": index, "code": code, "error": None}
        except Exception as error:  # noqa: BLE001 - per-step isolation
            return index, {
                "index": index,
                "code": "",
                "error": sanitize_error(error),
            }

    if workers == 1 or len(steps) <= 1:
        for index, step in enumerate(steps):
            _, results[index] = run(index, step)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(run, index, step) for index, step in enumerate(steps)]
            for future in futures:
                index, record = future.result()
                results[index] = record

    return results


def run_orchestration(title, description="", *, max_steps=3, workers=None,
                      review=None, provider=None, planner=None,
                      drafter=None, reviewer=None):
    """Plan a task, draft steps in parallel, then gate each proposal.

    Returns a report dict; nothing is ever executed or auto-approved.
    """
    planner = planner or (lambda t, d: plan_task(t, d, provider=provider))
    drafter = drafter or _default_drafter
    reviewer = reviewer or _default_reviewer
    review = _review_enabled() if review is None else bool(review)

    planned = planner(title, description)
    if not isinstance(planned, (list, tuple)):
        raise ValueError("Development plan must be a list of steps.")
    steps = [step for step in planned if isinstance(step, dict)][:max(1, int(max_steps))]
    if not steps:
        steps = [{"title": title, "description": description}]

    drafts = draft_steps(
        steps, drafter=drafter, provider=provider, workers=workers,
    )

    report = {
        "title": title,
        "workers": _workers_default() if workers is None else max(1, min(int(workers), MAX_WORKERS)),
        "review": review,
        "steps": [],
        "executed": False,
    }
    for step, draft in zip(steps, drafts):
        record = {
            "title": step.get("title", ""),
            "status": "pending",
            "task_id": None,
            "proposal": None,
            "test": None,
            "review": None,
            "error": draft["error"],
        }
        report["steps"].append(record)

        if draft["error"]:
            record["status"] = "draft_failed"
            continue

        try:
            task = create_development_task(
                step.get("title", title), step.get("description", description),
            )
            record["task_id"] = task["id"]
            update_task(task["id"], "in_progress")

            filename = step.get("filename")
            if not isinstance(filename, str) or not filename.strip():
                filename = f"automation/proposals/orchestrated_{task['id']}.py"
            prepared = prepare_code_change(task["id"], filename, draft["code"])
            proposal_path = prepared["proposal"]["path"]
            record["proposal"] = proposal_path

            test_result = test_python_file(safety.PROJECT_ROOT / proposal_path)
            record["test"] = {
                "passed": bool(test_result.get("passed")),
                "error": test_result.get("error"),
            }
            if not test_result.get("passed"):
                update_task(task["id"], "blocked", proposal_path=proposal_path)
                record["status"] = "blocked"
                continue

            if review:
                verdict = reviewer(step, draft["code"], provider)
                record["review"] = verdict
                if not verdict.get("approved", True):
                    update_task(task["id"], "blocked", proposal_path=proposal_path)
                    record["status"] = "review_rejected"
                    continue

            update_task(task["id"], "awaiting_approval", proposal_path=proposal_path)
            record["status"] = "awaiting_approval"
        except Exception as error:  # noqa: BLE001 - per-step isolation
            record["status"] = "failed"
            record["error"] = sanitize_error(error)
            logger.warning("Orchestration step failed: %s", record["error"])
            if record["task_id"]:
                try:
                    update_task(record["task_id"], "blocked")
                except ValueError:
                    pass

    statuses = [step["status"] for step in report["steps"]]
    if all(status == "awaiting_approval" for status in statuses):
        report["status"] = "awaiting_approval"
    elif any(status in {"blocked", "failed", "draft_failed", "review_rejected"} for status in statuses):
        report["status"] = "blocked"
    else:
        report["status"] = "partial"
    return report
