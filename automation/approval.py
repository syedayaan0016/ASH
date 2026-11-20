import json
from pathlib import Path

from automation.safety import (
    PROJECT_ROOT,
    PROPOSAL_ROOT,
    check_proposal_path,
)
from automation.test_engine import test_python_file

STATE_FILE = PROJECT_ROOT / "automation" / "state" / "approvals.json"


def _resolve_proposal(relative_path):
    candidate = Path(relative_path)

    if candidate.is_absolute():
        raise ValueError("Absolute paths are not allowed.")

    allowed, reason = check_proposal_path(str(candidate))
    if not allowed:
        raise ValueError(reason)

    resolved = (PROJECT_ROOT / candidate).resolve()

    if not resolved.is_relative_to(PROPOSAL_ROOT.resolve()):
        raise ValueError("Proposal is outside the proposals directory.")

    if resolved.is_symlink() or not resolved.is_file():
        raise ValueError("Proposal file is missing or unsafe.")

    if resolved.suffix != ".py":
        raise ValueError("Only Python proposals are supported.")

    return resolved


def _load_state(path):
    path = Path(path)
    if not path.exists():
        return {}

    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Approval state is invalid.")

    return data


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

    target = Path(state_path) if state_path else STATE_FILE
    target.parent.mkdir(parents=True, exist_ok=True)

    state = _load_state(target)
    key = str(proposal.relative_to(PROJECT_ROOT))

    state[key] = {
        "decision": decision,
        "syntax_checked": True,
    }

    temporary = target.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(state, indent=2),
        encoding="utf-8",
    )
    temporary.replace(target)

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
