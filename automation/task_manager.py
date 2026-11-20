import json
import uuid
from pathlib import Path
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TASK_FILE = PROJECT_ROOT / "automation" / "state" / "tasks.json"

VALID_STATUSES = {
    "pending",
    "in_progress",
    "completed",
    "blocked",
    "awaiting_approval",
    "approved",
    "rejected",
}


def now():
    return datetime.now(timezone.utc).isoformat()


def load_tasks(path=TASK_FILE):
    path = Path(path)

    if not path.exists():
        return []

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise ValueError("Task file is unreadable or invalid.")

    if not isinstance(data, list):
        raise ValueError("Task database must contain a list.")

    return data


def save_tasks(tasks, path=TASK_FILE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(tasks, indent=2),
        encoding="utf-8",
    )

    temporary.replace(path)


def add_task(title, description="", path=TASK_FILE):
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Task title cannot be empty.")

    if not isinstance(description, str):
        raise ValueError("Description must be text.")

    tasks = load_tasks(path)

    task = {
        "id": uuid.uuid4().hex[:8],
        "title": title.strip(),
        "description": description.strip(),
        "status": "pending",
        "created_at": now(),
        "updated_at": now(),
    }

    tasks.append(task)
    save_tasks(tasks, path)

    return task


def update_task(task_id, status, path=TASK_FILE, proposal_path=None):
    if status not in VALID_STATUSES:
        raise ValueError("Invalid task status.")

    tasks = load_tasks(path)

    for task in tasks:
        if task.get("id") == task_id:
            task["status"] = status
            if proposal_path is not None:
                task["proposal_path"] = proposal_path
            task["updated_at"] = now()
            save_tasks(tasks, path)
            return task

    raise ValueError("Task not found.")


def list_tasks(path=TASK_FILE):
    return load_tasks(path)
