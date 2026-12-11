import json
import uuid
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX platforms
    fcntl = None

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


@contextmanager
def _task_file_lock(path):
    """Serialize task-file access across threads/processes on POSIX systems."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = Path(str(path) + ".lock")

    if fcntl is None:  # pragma: no cover - fallback for platforms without fcntl
        yield
        return

    with lock_path.open("w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _load_tasks_unlocked(path):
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


def _save_tasks_unlocked(tasks, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(tasks, indent=2),
        encoding="utf-8",
    )

    temporary.replace(path)


def load_tasks(path=TASK_FILE):
    path = Path(path)

    with _task_file_lock(path):
        return _load_tasks_unlocked(path)


def save_tasks(tasks, path=TASK_FILE):
    path = Path(path)

    with _task_file_lock(path):
        _save_tasks_unlocked(tasks, path)


def add_task(title, description="", path=TASK_FILE):
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Task title cannot be empty.")

    if not isinstance(description, str):
        raise ValueError("Description must be text.")

    path = Path(path)

    with _task_file_lock(path):
        tasks = _load_tasks_unlocked(path)

        task = {
            "id": uuid.uuid4().hex[:8],
            "title": title.strip(),
            "description": description.strip(),
            "status": "pending",
            "desired_status": "pending",
            "created_at": now(),
            "updated_at": now(),
        }

        tasks.append(task)
        _save_tasks_unlocked(tasks, path)

        return task


def update_task(task_id, status, path=TASK_FILE, proposal_path=None,
                active_job_id=None, active_owner_nonce=None,
                recovery_reason=None, recovery_id=None):
    if status not in VALID_STATUSES:
        raise ValueError("Invalid task status.")

    path = Path(path)

    with _task_file_lock(path):
        tasks = _load_tasks_unlocked(path)

        for task in tasks:
            if task.get("id") == task_id:
                task["status"] = status
                task["desired_status"] = status
                if proposal_path is not None:
                    task["proposal_path"] = proposal_path
                if active_job_id is not None:
                    task["active_job_id"] = active_job_id
                if active_owner_nonce is not None:
                    task["active_owner_nonce"] = active_owner_nonce
                if recovery_reason is not None:
                    task["recovery_reason"] = recovery_reason
                if recovery_id is not None:
                    task["recovery_id"] = recovery_id
                task["updated_at"] = now()
                _save_tasks_unlocked(tasks, path)
                return task

        raise ValueError("Task not found.")


def list_tasks(path=TASK_FILE):
    return load_tasks(path)


def _safe_task_id(task_id):
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("Task ID must be a non-empty string.")
    if "/" in task_id or "\\" in task_id or ".." in task_id:
        raise ValueError("Invalid task ID.")
    return task_id.strip()


def task_lock(task_id, lock_dir=None):
    """Context manager providing a safe task-level lock.

    Uses a per-task lock file so the same task cannot be processed
    concurrently across threads or processes.
    """
    task_id = _safe_task_id(task_id)

    if lock_dir is None:
        lock_dir = Path(TASK_FILE).resolve().parent / "task_locks"
    else:
        lock_dir = Path(lock_dir)

    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / f"{task_id}.lock"

    @contextmanager
    def _lock():
        if fcntl is None:  # pragma: no cover
            yield
            return
        with lock_path.open("w", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    return _lock()


def claim_task(task_id, path=TASK_FILE):
    """Atomically mark a pending task as in_progress.

    Returns the task dict when it was successfully claimed, otherwise None.
    Raises ValueError if the task does not exist.
    """
    path = Path(path)
    task_id = _safe_task_id(task_id)

    with _task_file_lock(path):
        tasks = _load_tasks_unlocked(path)

        for task in tasks:
            if task.get("id") != task_id:
                continue

            if task.get("status") != "pending":
                return None

            task["status"] = "in_progress"
            task["desired_status"] = "in_progress"
            task["updated_at"] = now()
            _save_tasks_unlocked(tasks, path)
            return task

        raise ValueError("Task not found.")


def release_task(task_id, status="completed", path=TASK_FILE, proposal_path=None):
    """Release a previously claimed task with a terminal/next status."""
    if status not in VALID_STATUSES:
        raise ValueError("Invalid task status.")
    return update_task(task_id, status, path=path, proposal_path=proposal_path)


def is_task_running(task_id, path=TASK_FILE):
    """Return True when a task is currently marked in_progress."""
    path = Path(path)
    task_id = _safe_task_id(task_id)
    for task in load_tasks(path):
        if task.get("id") == task_id:
            return task.get("status") == "in_progress"
    return False


def _parse_timestamp(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    # Legacy records can carry naive timestamps; comparing them with the
    # timezone-aware "now" below raises TypeError instead of recovering the
    # stale task. Treat naive values as UTC, as now() does.
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def heartbeat_task(task_id, path=TASK_FILE):
    """Refresh updated_at for an in_progress task without changing its status.

    Returns the task when a heartbeat was recorded, otherwise None. Completed,
    failed, blocked, pending, or missing tasks are never revived or modified.
    """
    path = Path(path)
    task_id = _safe_task_id(task_id)

    with _task_file_lock(path):
        tasks = _load_tasks_unlocked(path)

        for task in tasks:
            if task.get("id") != task_id:
                continue

            if task.get("status") != "in_progress":
                return None

            task["updated_at"] = now()
            _save_tasks_unlocked(tasks, path)
            return task

        return None


def recover_stale_tasks(max_age_seconds=3600, path=TASK_FILE):
    """Mark tasks stuck in_progress beyond max_age_seconds as blocked."""
    path = Path(path)
    recovered = []

    with _task_file_lock(path):
        tasks = _load_tasks_unlocked(path)
        now_dt = datetime.now(timezone.utc)
        changed = False

        for task in tasks:
            if task.get("status") != "in_progress":
                continue

            updated_at = _parse_timestamp(task.get("updated_at") or task.get("created_at"))
            stale = updated_at is None or (now_dt - updated_at).total_seconds() >= max_age_seconds

            if stale:
                task["status"] = "blocked"
                task["updated_at"] = now()
                task["recovery_reason"] = "stale in_progress task recovered"
                recovered.append(task.get("id"))
                changed = True

        if changed:
            _save_tasks_unlocked(tasks, path)

    return recovered


# Aliases for compatibility with alternate naming.
cleanup_stale_tasks = recover_stale_tasks
reset_stale_tasks = recover_stale_tasks
release_stale_tasks = recover_stale_tasks


def desired_status_report(path=TASK_FILE):
    """Read-only list of tasks whose actual and desired statuses diverge.

    Legacy records without ``desired_status`` are treated as converged so old
    data never produces false divergences. This function never mutates state.
    """
    path = Path(path)
    with _task_file_lock(path):
        tasks = _load_tasks_unlocked(path)
    divergences = []
    for task in tasks:
        actual = task.get("status")
        desired = task.get("desired_status", actual)
        if actual != desired:
            divergences.append({
                "id": task.get("id"),
                "actual": actual,
                "desired": desired,
            })
    return divergences
