from pathlib import Path

from automation.safety import (
    PROJECT_ROOT,
    PROPOSAL_ROOT,
    check_proposal_path,
)

MAX_PROPOSAL_SIZE = 100_000


def create_proposal(relative_path, content):
    """Create a code proposal without executing it."""

    if not isinstance(relative_path, str):
        raise ValueError("Filename must be text.")

    if not isinstance(content, str) or not content.strip():
        raise ValueError("Proposal content cannot be empty.")

    size = len(content.encode("utf-8"))

    if size > MAX_PROPOSAL_SIZE:
        raise ValueError("Proposal exceeds the 100 KB limit.")

    allowed, reason = check_proposal_path(relative_path)

    if not allowed:
        raise PermissionError(reason)

    # Reject symlinks before resolving the destination.
    candidate = Path(relative_path)
    current = PROJECT_ROOT

    for part in candidate.parts:
        current = current / part

        if current.is_symlink():
            raise PermissionError("Symlinks are not allowed.")

    target = (PROJECT_ROOT / relative_path).resolve()
    proposal_root = PROPOSAL_ROOT.resolve()

    try:
        target.relative_to(proposal_root)
    except ValueError:
        raise PermissionError("Target escaped the proposal directory.")

    PROPOSAL_ROOT.mkdir(parents=True, exist_ok=True)
    # check_proposal_path allows nested paths under automation/proposals, so
    # create any missing subdirectories before opening the new file.
    target.parent.mkdir(parents=True, exist_ok=True)

    if target.exists():
        raise FileExistsError("Proposal already exists. Overwriting is disabled.")

    try:
        with target.open("x", encoding="utf-8") as file:
            file.write(content)
    except FileExistsError:
        raise FileExistsError("Proposal already exists.")

    return {
        "status": "proposal_created",
        "path": str(target.relative_to(PROJECT_ROOT)),
        "size_bytes": size,
        "executed": False,
    }
