from automation.task_manager import add_task, list_tasks, update_task
from automation.approval import decide_proposal
from automation.code_generator import create_proposal
from automation.test_engine import test_all_proposals
from automation.progress import generate_report


def create_development_task(title, description=""):
    return add_task(title, description)


def prepare_code_change(task_id, filename, code):
    tasks = list_tasks()

    task = next(
        (item for item in tasks if item["id"] == task_id),
        None,
    )

    if task is None:
        raise ValueError("Development task not found.")

    if task["status"] not in {"pending", "in_progress"}:
        raise ValueError("Task is not available for development.")

    proposal = create_proposal(filename, code)

    return {
        "task_id": task_id,
        "proposal": proposal,
        "requires_approval": True,
        "executed": False,
    }


def decide_task_proposal(task_id, decision):
    if decision not in {"approved", "rejected"}:
        raise ValueError("Decision must be approved or rejected.")

    task = next(
        (item for item in list_tasks() if item["id"] == task_id),
        None,
    )
    if task is None:
        raise ValueError("Development task not found.")
    if task["status"] != "awaiting_approval":
        raise ValueError("Task is not awaiting approval.")

    proposal_path = task.get("proposal_path")
    if not proposal_path:
        raise ValueError("Task has no saved proposal path.")

    result = decide_proposal(proposal_path, decision)
    update_task(task_id, decision)
    return result


def run_proposal_checks():
    results = test_all_proposals()

    return {
        "total": len(results),
        "passed": sum(item["passed"] for item in results),
        "failed": sum(not item["passed"] for item in results),
        "details": results,
    }


def get_dashboard():
    return {
        "progress": generate_report(),
        "proposal_checks": run_proposal_checks(),
    }


def print_dashboard():
    dashboard = get_dashboard()
    progress = dashboard["progress"]
    checks = dashboard["proposal_checks"]

    print("\n========== ASH AUTOPILOT ==========")
    print("DEVELOPMENT PROGRESS")
    print(f"Total tasks: {progress['total']}")
    print(f"Completed: {progress['completed']}")
    print(f"In progress: {progress['in_progress']}")
    print(f"Pending: {progress['pending']}")
    print(f"Blocked: {progress['blocked']}")
    print(f"Awaiting approval: {progress['awaiting_approval']}")
    print(f"Approved: {progress['approved']}")
    print(f"Rejected: {progress['rejected']}")
    print(f"Completion: {progress['completion_percentage']}%")

    print("\nPROPOSAL CHECKS")
    print(f"Total: {checks['total']}")
    print(f"Passed: {checks['passed']}")
    print(f"Failed: {checks['failed']}")

    print("===================================")

    return dashboard
