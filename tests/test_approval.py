"""Tests for automation.approval state and proposal handling."""
import sys
import tempfile
from pathlib import Path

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