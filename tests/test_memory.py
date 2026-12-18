"""Tests for core.memory profile management."""
import json
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import core.memory as cm


def _setup(tmp_path):
    mem_dir = tmp_path / "memory"
    mem_dir.mkdir()
    prof_file = mem_dir / "profile.json"
    return prof_file


def test_empty_profile_defaults():
    prof = cm.empty_profile()
    assert prof == {"version": 1, "enabled": False, "items": []}


def test_load_missing_profile_returns_empty(tmp_path):
    prof_file = _setup(tmp_path)
    cm.PROFILE_FILE = prof_file
    assert cm.load_profile() == cm.empty_profile()


def test_add_requires_enabled(tmp_path):
    prof_file = _setup(tmp_path)
    cm.PROFILE_FILE = prof_file
    with __import__("pytest").raises(PermissionError):
        cm.add_memory("likes tea", "general")


def test_add_and_list_memory(tmp_path):
    prof_file = _setup(tmp_path)
    cm.PROFILE_FILE = prof_file
    cm.set_memory_enabled(True)
    item = cm.add_memory("likes tea", "general")
    assert len(item["id"]) == 8
    items = cm.list_memories()
    assert len(items) == 1
    assert items[0]["content"] == "likes tea"


def test_memory_profile_and_lock_have_private_permissions(tmp_path):
    prof_file = _setup(tmp_path)
    cm.PROFILE_FILE = prof_file
    cm.set_memory_enabled(True)
    cm.add_memory("likes tea", "general")
    assert os.stat(prof_file).st_mode & 0o777 == 0o600
    assert os.stat(prof_file.parent).st_mode & 0o777 == 0o700
    assert os.stat(prof_file.with_name("profile.json.lock")).st_mode & 0o777 == 0o600


def test_delete_memory(tmp_path):
    prof_file = _setup(tmp_path)
    cm.PROFILE_FILE = prof_file
    cm.set_memory_enabled(True)
    item = cm.add_memory("likes tea", "general")
    assert cm.delete_memory(item["id"]) is True
    assert cm.list_memories() == []
    assert cm.delete_memory(item["id"]) is False


def test_update_memory(tmp_path):
    prof_file = _setup(tmp_path)
    cm.PROFILE_FILE = prof_file
    cm.set_memory_enabled(True)
    item = cm.add_memory("likes tea", "general")
    updated = cm.update_memory(item["id"], "likes coffee")
    assert updated is not None
    assert updated["content"] == "likes coffee"
    assert cm.update_memory("ffffffff", "x") is None


def test_validate_rejects_bad_structure(tmp_path):
    prof_file = _setup(tmp_path)
    cm.PROFILE_FILE = prof_file
    prof_file.write_text(json.dumps({"version": 1, "enabled": True, "items": [], "extra": 1}))
    try:
        cm.load_profile()
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_validate_rejects_invalid_json(tmp_path):
    prof_file = _setup(tmp_path)
    cm.PROFILE_FILE = prof_file
    prof_file.write_text("{not json")
    try:
        cm.load_profile()
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_concurrent_adds_no_lost_items(tmp_path):
    prof_file = _setup(tmp_path)
    cm.PROFILE_FILE = prof_file
    cm.set_memory_enabled(True)

    errors = []

    def worker(index):
        try:
            cm.add_memory(f"item {index}", "general")
        except Exception as error:  # pragma: no cover - failure path
            errors.append(error)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(cm.list_memories()) == 20
