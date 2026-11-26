import json
import os
import re
import uuid
from contextlib import contextmanager
from pathlib import Path
import sys

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX platforms
    fcntl = None
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
PROFILE_FILE = _PROJECT_ROOT / "memory" / "profile.json"

ALLOWED_CATEGORIES = {
    "general",
    "preference",
    "fact",
    "project",
    "goal"
}

MAX_ITEMS = 200
MAX_CONTENT_LENGTH = 1000
ID_PATTERN = re.compile(r"^[a-f0-9]{8}$")


@contextmanager
def _profile_lock():
    """Serialise profile access across threads and processes on POSIX."""
    path = Path(PROFILE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")

    if fcntl is None:  # pragma: no cover - fallback for platforms without fcntl
        yield
        return

    with lock_path.open("w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def empty_profile():
    return {
        "version": 1,
        "enabled": False,
        "items": []
    }


def validate_profile(profile):
    if not isinstance(profile, dict):
        raise ValueError("Memory profile must be an object.")

    if set(profile) != {"version", "enabled", "items"}:
        raise ValueError("Invalid memory profile structure.")

    if type(profile["version"]) is not int or profile["version"] != 1:
        raise ValueError("Unsupported memory profile version.")

    if not isinstance(profile["enabled"], bool):
        raise ValueError("Invalid memory enabled setting.")

    items = profile["items"]

    if not isinstance(items, list):
        raise ValueError("Memory items must be a list.")

    if len(items) > MAX_ITEMS:
        raise ValueError("Memory limit exceeded.")

    seen_ids = set()

    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Invalid memory entry.")

        if set(item) != {"id", "category", "content"}:
            raise ValueError("Invalid memory entry structure.")

        memory_id = item["id"]
        category = item["category"]
        content = item["content"]

        if not isinstance(memory_id, str):
            raise ValueError("Invalid memory ID.")

        if not ID_PATTERN.fullmatch(memory_id):
            raise ValueError("Malformed memory ID.")

        if memory_id in seen_ids:
            raise ValueError("Duplicate memory ID.")

        seen_ids.add(memory_id)

        if not isinstance(category, str):
            raise ValueError("Memory category must be text.")

        if category not in ALLOWED_CATEGORIES:
            raise ValueError("Invalid memory category.")

        if not isinstance(content, str):
            raise ValueError("Memory content must be text.")

        if not content.strip():
            raise ValueError("Memory content cannot be empty.")

        if len(content) > MAX_CONTENT_LENGTH:
            raise ValueError("Memory content is too long.")

    return True


def _load_profile_unlocked():
    if not PROFILE_FILE.exists():
        return empty_profile()

    try:
        with PROFILE_FILE.open("r", encoding="utf-8") as file:
            profile = json.load(file)

    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ValueError("Memory profile contains invalid JSON.") from error

    validate_profile(profile)
    return profile


def _save_profile_unlocked(profile):
    validate_profile(profile)

    PROFILE_FILE.parent.mkdir(parents=True, exist_ok=True)

    temp_file = PROFILE_FILE.with_name(
        PROFILE_FILE.name + ".tmp"
    )

    try:
        with temp_file.open("w", encoding="utf-8") as file:
            json.dump(
                profile,
                file,
                indent=2,
                ensure_ascii=False
            )
            file.flush()
            os.fsync(file.fileno())

        os.replace(temp_file, PROFILE_FILE)

    finally:
        if temp_file.exists():
            temp_file.unlink()


def load_profile():
    with _profile_lock():
        return _load_profile_unlocked()


def save_profile(profile):
    with _profile_lock():
        _save_profile_unlocked(profile)


def set_memory_enabled(enabled):
    if not isinstance(enabled, bool):
        raise ValueError("Enabled must be True or False.")

    with _profile_lock():
        profile = _load_profile_unlocked()
        profile["enabled"] = enabled
        _save_profile_unlocked(profile)

    return enabled


def add_memory(content, category="general"):
    if not isinstance(content, str):
        raise ValueError("Memory content must be text.")

    content = content.strip()

    if not content:
        raise ValueError("Memory content cannot be empty.")

    if len(content) > MAX_CONTENT_LENGTH:
        raise ValueError("Memory content is too long.")

    if not isinstance(category, str):
        raise ValueError("Memory category must be text.")

    if category not in ALLOWED_CATEGORIES:
        raise ValueError("Unsupported memory category.")

    with _profile_lock():
        profile = _load_profile_unlocked()

        if not profile["enabled"]:
            raise PermissionError("Personal memory is disabled.")

        if len(profile["items"]) >= MAX_ITEMS:
            raise ValueError("Memory storage limit reached.")

        item = {
            "id": uuid.uuid4().hex[:8],
            "category": category,
            "content": content
        }

        profile["items"].append(item)
        _save_profile_unlocked(profile)

    return item


def list_memories():
    return load_profile()["items"]


def delete_memory(memory_id):
    if not isinstance(memory_id, str):
        raise ValueError("Memory ID must be text.")

    if not ID_PATTERN.fullmatch(memory_id):
        raise ValueError("Invalid memory ID.")

    with _profile_lock():
        profile = _load_profile_unlocked()

        original_count = len(profile["items"])

        profile["items"] = [
            item for item in profile["items"]
            if item["id"] != memory_id
        ]

        if len(profile["items"]) == original_count:
            return False

        _save_profile_unlocked(profile)
    return True


def update_memory(memory_id, content):
    if not isinstance(memory_id, str):
        raise ValueError("Memory ID must be text.")

    if not ID_PATTERN.fullmatch(memory_id):
        raise ValueError("Invalid memory ID.")

    if not isinstance(content, str):
        raise ValueError("Memory content must be text.")

    content = content.strip()

    if not content:
        raise ValueError("Memory content cannot be empty.")

    if len(content) > MAX_CONTENT_LENGTH:
        raise ValueError("Memory content is too long.")

    with _profile_lock():
        profile = _load_profile_unlocked()

        for item in profile["items"]:
            if item["id"] == memory_id:
                item["content"] = content
                _save_profile_unlocked(profile)
                return item

    return None
