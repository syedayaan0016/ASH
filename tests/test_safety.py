"""Tests for automation.safety path checks."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from automation.safety import (
    check_proposal_path,
    iter_proposal_files,
    PROJECT_ROOT,
    PROPOSAL_ROOT,
)


def test_safe_proposal_path():
    ok, reason = check_proposal_path("automation/proposals/x.py")
    assert ok is True


def test_rejects_absolute():
    ok, _ = check_proposal_path("/tmp/x.py")
    assert ok is False


def test_rejects_traversal():
    ok, _ = check_proposal_path("automation/proposals/../x.py")
    assert ok is False


def test_rejects_bad_extension():
    ok, _ = check_proposal_path("automation/proposals/x.sh")
    assert ok is False


def test_rejects_outside_proposals():
    ok, _ = check_proposal_path("core/assistant.py")
    assert ok is False


def test_rejects_root_itself():
    ok, _ = check_proposal_path("automation/proposals")
    assert ok is False


def test_create_proposal_creates_nested_directories():
    import automation.code_generator as cg
    import automation.safety as sf

    relative = "automation/proposals/subdir/mod.py"
    result = cg.create_proposal(relative, "x = 1\n")

    assert result["path"] == relative
    assert (sf.PROJECT_ROOT / relative).read_text(encoding="utf-8") == "x = 1\n"


def test_iter_proposal_files_skips_symlinked_dirs_and_files(tmp_path):
    proposals = tmp_path / "proposals"
    outside = tmp_path / "outside"
    proposals.mkdir()
    outside.mkdir()

    (proposals / "real.py").write_text("x = 1\n")
    outside_file = outside / "secret.py"
    outside_file.write_text("SECRET = 1\n")

    (proposals / "linked_dir").symlink_to(outside, target_is_directory=True)
    (proposals / "linked_file.py").symlink_to(outside_file)

    found = [path.name for path in iter_proposal_files(proposals)]
    assert found == ["real.py"]
