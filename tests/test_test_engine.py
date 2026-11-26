"""Regression tests for symlink-safe proposal scanning."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import automation.test_engine as te


def test_test_all_proposals_skips_symlinked_directory(tmp_path, monkeypatch):
    proposals = tmp_path / "proposals"
    outside = tmp_path / "outside"
    proposals.mkdir()
    outside.mkdir()
    (proposals / "real.py").write_text("x = 1\n")
    (outside / "hidden.py").write_text("SECRET = 1\n")
    (proposals / "linked").symlink_to(outside, target_is_directory=True)

    monkeypatch.setattr(te, "PROPOSAL_ROOT", proposals)

    results = te.test_all_proposals()
    assert [item["file"] for item in results] == ["real.py"]
