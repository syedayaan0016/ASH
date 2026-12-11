"""Tests for automation.task_manager."""
import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import automation.task_manager as tm


def test_add_task_records_desired_status(tmp_path):
    path = tmp_path / "tasks.json"
    task = tm.add_task("t", "d", path=path)
    assert task["desired_status"] == "pending"
    assert task["status"] == "pending"


def test_desired_status_report_detects_divergence(tmp_path):
    path = tmp_path / "tasks.json"
    task = tm.add_task("t", "d", path=path)
    tasks = json.loads(path.read_text(encoding="utf-8"))
    tasks[0]["status"] = "blocked"
    path.write_text(json.dumps(tasks), encoding="utf-8")

    report = tm.desired_status_report(path=path)

    assert report == [{
        "id": task["id"], "actual": "blocked", "desired": "pending"
    }]


def test_add_and_update(tmp_path):
    path = tmp_path / "tasks.json"
    task = tm.add_task("t", "d", path=path)
    assert task["status"] == "pending"
    updated = tm.update_task(task["id"], "completed", path=path)
    assert updated["status"] == "completed"
    assert tm.list_tasks(path=path)[0]["status"] == "completed"


def test_update_missing_raises(tmp_path):
    path = tmp_path / "tasks.json"
    path.write_text("[]")
    try:
        tm.update_task("missing", "completed", path=path)
        assert False
    except ValueError:
        pass


def test_invalid_status_raises(tmp_path):
    path = tmp_path / "tasks.json"
    try:
        tm.update_task("x", "nope", path=path)
        assert False
    except ValueError:
        pass


def test_empty_title_raises(tmp_path):
    path = tmp_path / "tasks.json"
    try:
        tm.add_task("  ", path=path)
        assert False
    except ValueError:
        pass


def test_concurrent_updates_no_corruption(tmp_path):
    path = tmp_path / "tasks.json"
    # seed several tasks
    tasks = [{"id": f"t{i}", "status": "pending"} for i in range(20)]
    # normalize to full schema-ish
    full = []
    for t in tasks:
        full.append({
            "id": t["id"],
            "title": "t",
            "description": "",
            "status": "pending",
            "created_at": "x",
            "updated_at": "x",
        })
    path.write_text(json.dumps(full))

    def worker(i):
        tm.update_task(f"t{i}", "completed", path=path)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    loaded = tm.load_tasks(path=path)
    assert len(loaded) == 20
    assert all(t["status"] == "completed" for t in loaded)


def test_load_missing_returns_empty(tmp_path):
    path = tmp_path / "nope.json"
    assert tm.load_tasks(path=path) == []

def test_task_lock_released_after_exception(tmp_path):
    lock_dir = tmp_path / "locks"
    try:
        with tm.task_lock("task-1", lock_dir=lock_dir):
            raise RuntimeError("boom")
    except RuntimeError:
        pass

    acquired = False
    with tm.task_lock("task-1", lock_dir=lock_dir):
        acquired = True
    assert acquired is True


def test_file_lock_released_after_exception(tmp_path):
    path = tmp_path / "tasks.json"
    try:
        with tm._task_file_lock(path):
            raise ValueError("boom")
    except ValueError:
        pass

    assert tm.load_tasks(path=path) == []


def test_recover_stale_tasks_old_recent_missing_malformed(tmp_path):
    path = tmp_path / "tasks.json"
    from datetime import datetime, timedelta, timezone

    old_time = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    recent_time = datetime.now(timezone.utc).isoformat()

    tasks = [
        {
            "id": "old",
            "title": "t",
            "description": "",
            "status": "in_progress",
            "created_at": old_time,
            "updated_at": old_time,
        },
        {
            "id": "recent",
            "title": "t",
            "description": "",
            "status": "in_progress",
            "created_at": recent_time,
            "updated_at": recent_time,
        },
        {
            "id": "missing",
            "title": "t",
            "description": "",
            "status": "in_progress",
            "created_at": "",
            "updated_at": "",
        },
        {
            "id": "malformed",
            "title": "t",
            "description": "",
            "status": "in_progress",
            "created_at": "not-a-timestamp",
            "updated_at": "not-a-timestamp",
        },
        {
            "id": "done",
            "title": "t",
            "description": "",
            "status": "completed",
            "created_at": old_time,
            "updated_at": old_time,
        },
    ]
    path.write_text(__import__("json").dumps(tasks))

    recovered = tm.recover_stale_tasks(max_age_seconds=3600, path=path)
    assert set(recovered) == {"old", "missing", "malformed"}

    loaded = {t["id"]: t for t in tm.load_tasks(path=path)}
    assert loaded["old"]["status"] == "blocked"
    assert loaded["recent"]["status"] == "in_progress"
    assert loaded["missing"]["status"] == "blocked"
    assert loaded["malformed"]["status"] == "blocked"
    assert loaded["done"]["status"] == "completed"


def test_heartbeat_task_active_completed_failed_blocked(tmp_path):
    path = tmp_path / "tasks.json"
    from datetime import datetime, timedelta, timezone

    old_time = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    tasks = [
        {"id": "active", "title": "t", "description": "", "status": "in_progress",
         "created_at": old_time, "updated_at": old_time},
        {"id": "completed", "title": "t", "description": "", "status": "completed",
         "created_at": old_time, "updated_at": old_time},
        {"id": "failed", "title": "t", "description": "", "status": "failed" if "failed" in tm.VALID_STATUSES else "blocked",
         "created_at": old_time, "updated_at": old_time},
        {"id": "blocked", "title": "t", "description": "", "status": "blocked",
         "created_at": old_time, "updated_at": old_time},
    ]
    # VALID_STATUSES has no "failed"; use "blocked" for failed-like if needed.
    tasks[2]["status"] = "blocked"
    path.write_text(__import__("json").dumps(tasks))

    assert tm.heartbeat_task("active", path=path) is not None
    assert tm.heartbeat_task("completed", path=path) is None
    assert tm.heartbeat_task("failed", path=path) is None
    assert tm.heartbeat_task("blocked", path=path) is None
    assert tm.heartbeat_task("missing", path=path) is None

    loaded = {t["id"]: t for t in tm.load_tasks(path=path)}
    assert loaded["active"]["status"] == "in_progress"
    assert loaded["completed"]["updated_at"] == old_time
    assert loaded["blocked"]["updated_at"] == old_time


def test_heartbeat_task_keeps_active_task_from_stale_recovery(tmp_path):
    path = tmp_path / "tasks.json"
    from datetime import datetime, timedelta, timezone

    old_time = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    task = {
        "id": "active",
        "title": "t",
        "description": "",
        "status": "in_progress",
        "created_at": old_time,
        "updated_at": old_time,
    }
    path.write_text(__import__("json").dumps([task]))

    assert tm.heartbeat_task("active", path=path) is not None
    recovered = tm.recover_stale_tasks(max_age_seconds=3600, path=path)
    assert recovered == []
    loaded = tm.load_tasks(path=path)[0]
    assert loaded["status"] == "in_progress"


def test_heartbeat_task_long_running_refreshes_timestamp(tmp_path):
    path = tmp_path / "tasks.json"
    from datetime import datetime, timedelta, timezone

    old_time = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    task = {
        "id": "long",
        "title": "t",
        "description": "",
        "status": "in_progress",
        "created_at": old_time,
        "updated_at": old_time,
    }
    path.write_text(__import__("json").dumps([task]))

    before = tm.load_tasks(path=path)[0]["updated_at"]
    result = tm.heartbeat_task("long", path=path)
    after = tm.load_tasks(path=path)[0]["updated_at"]
    assert result is not None
    assert after != before
    assert after > before


def test_recover_stale_tasks_handles_naive_legacy_timestamps(tmp_path):
    from datetime import datetime, timedelta, timezone

    path = tmp_path / "tasks.json"
    old_naive = (datetime.now(timezone.utc) - timedelta(hours=2)).replace(tzinfo=None).isoformat()
    recent_naive = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    path.write_text(__import__("json").dumps([
        {"id": "old-naive", "status": "in_progress", "updated_at": old_naive},
        {"id": "recent-naive", "status": "in_progress", "updated_at": recent_naive},
    ]))

    assert tm.recover_stale_tasks(max_age_seconds=3600, path=path) == ["old-naive"]
    loaded = {t["id"]: t for t in tm.load_tasks(path=path)}
    assert loaded["old-naive"]["status"] == "blocked"
    assert loaded["recent-naive"]["status"] == "in_progress"


def test_cross_process_concurrent_updates_no_corruption(tmp_path):
    import json
    import subprocess
    import sys

    path = tmp_path / "tasks.json"
    n = 40
    tasks = []
    for i in range(n):
        tasks.append({
            "id": f"t{i}",
            "title": "t",
            "description": "",
            "status": "pending",
            "created_at": "x",
            "updated_at": "x",
        })
    path.write_text(json.dumps(tasks))

    root = str(Path(__file__).resolve().parents[1])

    def worker_code(start, step):
        return f"""
import sys
sys.path.insert(0, {root!r})
from pathlib import Path
import automation.task_manager as tm
path = Path({str(path)!r})
for i in range({start}, {n}, {step}):
    tm.update_task(f"t{{i}}", "completed", path=path)
"""

    p1 = subprocess.Popen([sys.executable, "-c", worker_code(0, 2)],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env={**dict(__import__("os").environ), "PYTHONPATH": root})
    p2 = subprocess.Popen([sys.executable, "-c", worker_code(1, 2)],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env={**dict(__import__("os").environ), "PYTHONPATH": root})
    assert p1.wait(timeout=30) == 0
    assert p2.wait(timeout=30) == 0

    loaded = tm.load_tasks(path=path)
    assert len(loaded) == n
    assert all(t["status"] == "completed" for t in loaded)


def test_cross_process_duplicate_claim(tmp_path):
    import subprocess
    import sys

    path = tmp_path / "tasks.json"
    path.write_text(__import__("json").dumps([{
        "id": "shared",
        "title": "t",
        "description": "",
        "status": "pending",
        "created_at": "x",
        "updated_at": "x",
    }]))

    root = str(Path(__file__).resolve().parents[1])
    code = f"""
import sys
sys.path.insert(0, {root!r})
from pathlib import Path
import automation.task_manager as tm
path = Path({str(path)!r})
result = tm.claim_task("shared", path=path)
print("CLAIMED" if result is not None else "NOT_CLAIMED")
"""

    procs = [
        subprocess.Popen([sys.executable, "-c", code],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env={**dict(__import__("os").environ), "PYTHONPATH": root})
        for _ in range(2)
    ]
    outputs = [p.communicate(timeout=30)[0].decode().strip() for p in procs]
    assert outputs.count("CLAIMED") == 1
    assert outputs.count("NOT_CLAIMED") == 1


def test_cross_process_lock_released_after_unexpected_exit(tmp_path):
    import subprocess
    import sys
    import time

    lock_dir = tmp_path / "locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    root = str(Path(__file__).resolve().parents[1])

    code = f"""
import sys, time
sys.path.insert(0, {root!r})
from pathlib import Path
import automation.task_manager as tm
lock_dir = Path({str(lock_dir)!r})
with tm.task_lock("crash", lock_dir=lock_dir):
    time.sleep(30)
"""

    proc = subprocess.Popen([sys.executable, "-c", code],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env={**dict(__import__("os").environ), "PYTHONPATH": root})
    time.sleep(0.5)
    proc.terminate()
    proc.wait(timeout=10)

    acquired = False
    with tm.task_lock("crash", lock_dir=lock_dir):
        acquired = True
    assert acquired is True


def test_task_lock_fallback_without_fcntl(monkeypatch, tmp_path):
    lock_dir = tmp_path / "locks"
    monkeypatch.setattr(tm, "fcntl", None)

    acquired = False
    with tm.task_lock("fallback", lock_dir=lock_dir):
        acquired = True
    assert acquired is True

    path = tmp_path / "tasks.json"
    with tm._task_file_lock(path):
        assert path.parent.exists()
