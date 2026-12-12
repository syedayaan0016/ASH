import json
import os
import shutil
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None

from automation.safety import (
    PROJECT_ROOT,
    PROPOSAL_ROOT,
    check_proposal_path,
    iter_proposal_files,
)
from automation.test_engine import test_python_file

STATE_DIR = PROJECT_ROOT / "automation" / "state"
STATE_FILE = STATE_DIR / "approvals.json"


def _resolve_state_path(path=None):
    candidate = Path(path) if path is not None else STATE_FILE

    if ".." in candidate.parts:
        raise ValueError("State path traversal is not allowed.")

    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate

    try:
        relative = candidate.relative_to(PROJECT_ROOT)
    except ValueError:
        raise ValueError("State path is outside the project.")

    if candidate.parent != STATE_DIR:
        raise ValueError("State files must be inside automation/state.")

    current = PROJECT_ROOT

    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Symlinks are not allowed in state paths.")

    STATE_DIR.mkdir(parents=True, exist_ok=True)

    if candidate.exists() and not candidate.is_file():
        raise ValueError("State path must be a regular file.")

    return candidate


def _resolve_proposal(relative_path):
    candidate = Path(relative_path)

    if candidate.is_absolute():
        raise ValueError("Absolute paths are not allowed.")

    allowed, reason = check_proposal_path(str(candidate))
    if not allowed:
        raise ValueError(reason)

    current = PROJECT_ROOT

    for part in candidate.parts:
        current = current / part

        if current.is_symlink():
            raise ValueError("Symlinks are not allowed.")

    resolved = (PROJECT_ROOT / candidate).resolve()

    if not resolved.is_relative_to(PROPOSAL_ROOT.resolve()):
        raise ValueError("Proposal is outside the proposals directory.")

    if resolved.is_symlink() or not resolved.is_file():
        raise ValueError("Proposal file is missing or unsafe.")

    if resolved.suffix != ".py":
        raise ValueError("Only Python proposals are supported.")

    return resolved


def _load_state(path):
    path = _resolve_state_path(path)

    if not path.exists():
        return {}

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise ValueError("Approval state is unreadable or invalid.")

    if not isinstance(data, dict):
        raise ValueError("Approval state is invalid.")

    return data


def _save_state(path, state):
    path = _resolve_state_path(path)

    fd, temporary = tempfile.mkstemp(
        prefix="approvals_",
        suffix=".tmp",
        dir=STATE_DIR,
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(state, file, indent=2)

        os.replace(temporary, path)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def _state_lock(path):
    """Serialize approval-state read-modify-write across threads/processes."""
    lock_path = Path(str(path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if fcntl is None:  # pragma: no cover - non-POSIX
        yield
        return
    with lock_path.open("w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def decide_proposal(relative_path, decision, state_path=None):
    if decision not in {"approved", "rejected"}:
        raise ValueError("Decision must be approved or rejected.")

    proposal = _resolve_proposal(relative_path)

    if decision == "approved":
        result = test_python_file(proposal)
        if not result["passed"]:
            raise ValueError(
                f"Proposal failed syntax check: {result['error']}"
            )

    target = _resolve_state_path(state_path)

    with _state_lock(target):
        state = _load_state(target)

        key = str(proposal.relative_to(PROJECT_ROOT))

        state[key] = {
            "decision": decision,
            "syntax_checked": True,
        }

        _save_state(target, state)

    return state[key]


def _resolve_apply_target(proposal):
    """Resolve the project file a proposal would write to, safely."""
    relative = proposal.relative_to(PROPOSAL_ROOT)
    if relative.suffix.lower() != ".py":
        raise ValueError("Only Python proposals can be applied.")

    current = PROJECT_ROOT
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Symlinks are not allowed in apply paths.")

    target = (PROJECT_ROOT / relative).resolve()
    try:
        target.relative_to(PROJECT_ROOT.resolve())
    except ValueError:
        raise ValueError("Apply target is outside the project.")
    if target.is_relative_to(PROPOSAL_ROOT.resolve()):
        raise ValueError("Apply target cannot be inside the proposals directory.")
    return target


def apply_approved_proposal(relative_path, state_path=None):
    """Apply an approved, syntax-checked proposal to its project target.

    The existing target is copied to a timestamped ``.bak`` before an atomic
    replace, so this never destroys prior work. The approval record is updated
    with the applied timestamp and backup path.
    """
    proposal = _resolve_proposal(relative_path)
    key = str(proposal.relative_to(PROJECT_ROOT))

    target_state = _resolve_state_path(state_path)
    state = _load_state(target_state)
    record = state.get(key)
    if not isinstance(record, dict) or record.get("decision") != "approved":
        raise ValueError("Proposal is not approved.")
    if not record.get("syntax_checked"):
        raise ValueError("Proposal has not passed a syntax check.")

    result = test_python_file(proposal)
    if not result["passed"]:
        raise ValueError(f"Proposal failed syntax check: {result['error']}")

    target = _resolve_apply_target(proposal)
    target.parent.mkdir(parents=True, exist_ok=True)

    backup_path = None
    if target.exists():
        backup_path = target.with_name(
            f"{target.name}.{uuid.uuid4().hex[:8]}.bak"
        )
        shutil.copy2(target, backup_path)

    temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        temporary.write_text(proposal.read_text(encoding="utf-8"), encoding="utf-8")
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()

    record["applied_at"] = datetime.now(timezone.utc).isoformat()
    if backup_path is not None:
        record["backup_path"] = str(backup_path)
    state[key] = record
    _save_state(target_state, state)

    return {
        "status": "applied",
        "proposal": key,
        "target": str(target.relative_to(PROJECT_ROOT)),
        "backup": str(backup_path) if backup_path is not None else None,
    }


def review_proposals():
    PROPOSAL_ROOT.mkdir(parents=True, exist_ok=True)
    state = _load_state(STATE_FILE)
    results = []

    for path in sorted(iter_proposal_files(PROPOSAL_ROOT)):
        relative = str(path.relative_to(PROJECT_ROOT))
        syntax = test_python_file(path)

        results.append({
            "file": relative,
            "syntax_passed": syntax["passed"],
            "decision": state.get(relative, {}).get(
                "decision", "pending"
            ),
        })

    return results


def read_proposal(relative_path, max_chars=20000):
    """Read bounded proposal source after applying the same path/symlink checks."""
    if not isinstance(max_chars, int) or max_chars < 1:
        raise ValueError("Maximum proposal size must be positive.")
    proposal = _resolve_proposal(relative_path)
    with proposal.open("r", encoding="utf-8") as source:
        content = source.read(max_chars + 1)
    truncated = len(content) > max_chars
    if truncated:
        content = content[:max_chars]
    return {"file": str(proposal.relative_to(PROJECT_ROOT)), "content": content, "truncated": truncated}
