import logging

from automation.ai_planner import draft_code
from automation.coordinator import (
    create_development_task,
    prepare_code_change,
)
from automation.llm_providers import sanitize_error
from automation.safety import PROJECT_ROOT
from automation.test_engine import test_python_file
from automation.task_manager import update_task

logger = logging.getLogger("ash.autopilot")


def run_cycle(title, description, filename):
    task = create_development_task(title, description)
    task_id = task["id"]

    try:
        update_task(task_id, "in_progress")

        print("[1/4] Asking the configured provider to draft code...")
        code = draft_code(title, description)

        print("[2/4] Creating isolated proposal...")
        result = prepare_code_change(task_id, filename, code)
        proposal = result["proposal"]

        proposal_path = PROJECT_ROOT / proposal["path"]

        print("[3/4] Checking proposal syntax...")
        check = test_python_file(proposal_path)

        if not check["passed"]:
            update_task(task_id, "blocked")
            return {
                "status": "blocked",
                "task_id": task_id,
                "error": check["error"],
                "executed": False,
            }

        print("[4/4] Awaiting human approval...")
        update_task(
            task_id,
            "awaiting_approval",
            proposal_path=proposal["path"],
        )

        return {
            "status": "awaiting_approval",
            "task_id": task_id,
            "proposal": proposal["path"],
            "executed": False,
        }

    except Exception as error:  # noqa: BLE001
        sanitized = sanitize_error(error)
        try:
            update_task(task_id, "blocked")
        except ValueError:
            pass
        logger.warning("Autopilot cycle failed: %s", sanitized)
        return {
            "status": "blocked",
            "task_id": task_id,
            "error": sanitized,
            "executed": False,
        }
