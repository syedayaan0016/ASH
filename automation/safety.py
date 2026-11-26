import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROPOSAL_ROOT = PROJECT_ROOT / "automation" / "proposals"

ALLOWED_EXTENSIONS = {
    ".py",
    ".md",
    ".json",
    ".txt",
}


def check_proposal_path(relative_path):
    """Check whether a proposed file is safe to create."""

    candidate = Path(relative_path)

    if candidate.is_absolute():
        return False, "Absolute paths are not allowed."

    if ".." in candidate.parts:
        return False, "Parent-directory traversal is not allowed."

    if candidate.suffix.lower() not in ALLOWED_EXTENSIONS:
        return False, "File extension is not permitted."

    try:
        resolved = (PROJECT_ROOT / candidate).resolve()
        proposal_root = PROPOSAL_ROOT.resolve()

        resolved.relative_to(proposal_root)

    except ValueError:
        return False, "Writes are restricted to automation/proposals."

    except OSError:
        return False, "Unable to validate the requested path."

    if resolved == proposal_root:
        return False, "A filename is required."

    return True, "Proposal path approved."


def iter_proposal_files(root=None):
    """Yield regular ``.py`` files inside ``root`` without following symlinks.

    Directory symlinks are pruned during traversal and file symlinks are
    skipped. Every yielded file is additionally resolved and verified to stay
    inside the (resolved) proposal root.
    """
    root = Path(root) if root is not None else PROPOSAL_ROOT
    root_resolved = root.resolve()

    for directory, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [
            name for name in dirnames
            if not (Path(directory) / name).is_symlink()
        ]

        for name in sorted(filenames):
            path = Path(directory) / name
            if path.suffix.lower() != ".py" or path.is_symlink():
                continue
            if not path.is_file():
                continue
            try:
                path.resolve().relative_to(root_resolved)
            except (OSError, ValueError):
                continue
            yield path


def check_core_modification():
    """Core modifications require a separate approval workflow."""
    return False, "Direct core modification is disabled."
