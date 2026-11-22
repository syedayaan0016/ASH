import json
import os
import tempfile
from pathlib import Path

from automation.safety import (
    PROJECT_ROOT,
    PROPOSAL_ROOT,
    check_proposal_path,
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
    state = _load_state(target)

    key = str(proposal.relative_to(PROJECT_ROOT))

    state[key] = {
        "decision": decision,
        "syntax_checked": True,
    }

    _save_state(target, state)

    return state[key]


def review_proposals():
    PROPOSAL_ROOT.mkdir(parents=True, exist_ok=True)
    state = _load_state(STATE_FILE)
    results = []

    for path in sorted(PROPOSAL_ROOT.rglob("*.py")):
        if path.is_symlink() or not path.is_file():
            continue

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
