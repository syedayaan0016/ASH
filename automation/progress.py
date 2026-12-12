from automation.task_manager import list_tasks


def generate_report(path=None):
    """Generate a development progress summary."""

    tasks = list_tasks() if path is None else list_tasks(path)

    statuses = {
        "pending": 0,
        "in_progress": 0,
        "completed": 0,
        "blocked": 0,
        "awaiting_approval": 0,
        "approved": 0,
        "rejected": 0,
    }

    for task in tasks:
        status = task.get("status")

        if status in statuses:
            statuses[status] += 1

    total = len(tasks)
    completed = statuses["completed"]

    percentage = (
        round((completed / total) * 100, 1)
        if total else 0.0
    )

    return {
        "total": total,
        "pending": statuses["pending"],
        "in_progress": statuses["in_progress"],
        "completed": completed,
        "blocked": statuses["blocked"],
        "awaiting_approval": statuses["awaiting_approval"],
        "approved": statuses["approved"],
        "rejected": statuses["rejected"],
        "completion_percentage": percentage,
    }


def print_report(path=None):
    report = generate_report(path)

    print("\n========== ASH DEVELOPMENT REPORT ==========")
    print(f"Total tasks:       {report['total']}")
    print(f"Pending:           {report['pending']}")
    print(f"In progress:       {report['in_progress']}")
    print(f"Completed:         {report['completed']}")
    print(f"Blocked:           {report['blocked']}")
    print(f"Awaiting approval: {report['awaiting_approval']}")
    print(f"Approved:          {report['approved']}")
    print(f"Rejected:          {report['rejected']}")
    print("--------------------------------------------")
    print(f"Completion:        {report['completion_percentage']}%")
    print("============================================")

    return report
