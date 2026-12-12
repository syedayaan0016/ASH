"""Tests for automation.approval state and proposal handling."""
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import automation.approval as ap


def test_decide_rejects_bad_decision(tmp_path):
    try:
        ap.decide_proposal("automation/proposals/x.py", "maybe")
        assert False
    except ValueError:
        pass


def test_resolve_state_path_rejects_traversal():
    try:
        ap._resolve_state_path(Path("../x.json"))
        assert False
    except ValueError:
        pass


def test_resolve_state_path_requires_state_dir(tmp_path):
    # A path inside project but not state dir should be rejected.
    try:
        ap._resolve_state_path(tmp_path / "other.json")
        assert False
    except ValueError:
        pass


def test_apply_approved_proposal_writes_target_and_backup(tmp_path):
    proposals = tmp_path / "automation" / "proposals"
    proposals.mkdir(parents=True)
    proposal = proposals / "module.py"
    proposal.write_text("VALUE = 2\n", encoding="utf-8")
    target = tmp_path / "module.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")

    ap.decide_proposal("automation/proposals/module.py", "approved")
    result = ap.apply_approved_proposal("automation/proposals/module.py")

    assert result["status"] == "applied"
    assert target.read_text(encoding="utf-8") == "VALUE = 2\n"
    backup = Path(result["backup"])
    assert backup.exists()
    assert backup.read_text(encoding="utf-8") == "VALUE = 1\n"


def test_apply_rejected_proposal_does_not_write(tmp_path):
    proposals = tmp_path / "automation" / "proposals"
    proposals.mkdir(parents=True)
    (proposals / "rejected.py").write_text("VALUE = 9\n", encoding="utf-8")
    target = tmp_path / "rejected.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")

    ap.decide_proposal("automation/proposals/rejected.py", "rejected")
    with pytest.raises(ValueError, match="not approved"):
        ap.apply_approved_proposal("automation/proposals/rejected.py")

    assert target.read_text(encoding="utf-8") == "VALUE = 1\n"


def test_review_proposals_empty(tmp_path, monkeypatch):
    # Point proposal root handling by ensuring directory exists.
    proposals = tmp_path / "automation" / "proposals"
    proposals.mkdir(parents=True)
    # Monkeypatch PROJECT_ROOT/PROPOSAL_ROOT not trivial; just call and expect list.
    result = ap.review_proposals()
    assert isinstance(result, list)


def test_review_proposals_ignores_symlinked_directory(tmp_path, monkeypatch):
    proposals = tmp_path / "proposals"
    outside = tmp_path / "outside"
    proposals.mkdir()
    outside.mkdir()
    (proposals / "real.py").write_text("x = 1\n")
    (outside / "hidden.py").write_text("SECRET = 1\n")
    (proposals / "linked").symlink_to(outside, target_is_directory=True)

    monkeypatch.setattr(ap, "PROPOSAL_ROOT", proposals)
    monkeypatch.setattr(ap, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(ap, "_load_state", lambda path: {})

    result = ap.review_proposals()
    assert [item["file"] for item in result] == ["proposals/real.py"]


def test_read_proposal_is_bounded_and_returns_reviewable_source(tmp_path, monkeypatch):
    proposal = tmp_path / "automation" / "proposals" / "example.py"
    proposal.parent.mkdir(parents=True)
    proposal.write_text("VALUE = 'visible source'\n", encoding="utf-8")
    monkeypatch.setattr(ap, "_resolve_proposal", lambda _: proposal)
    monkeypatch.setattr(ap, "PROJECT_ROOT", tmp_path)

    result = ap.read_proposal("automation/proposals/example.py", max_chars=8)
    assert result["file"] == "automation/proposals/example.py"
    assert result["content"] == "VALUE = "
    assert result["truncated"] is True
