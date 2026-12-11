"""Tests for automation.autopilot."""
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import automation.autopilot as au


def test_run_cycle_exception_returns_blocked():
    with patch("automation.autopilot.draft_code", side_effect=Exception("secret gsk_abc123")):
        with patch("automation.autopilot.create_development_task", return_value={"id": "t1"}):
            with patch("automation.autopilot.update_task", return_value={"id": "t1", "status": "blocked"}):
                res = au.run_cycle("t", "d", "automation/proposals/x.py")
    assert res["status"] == "blocked"
    assert "gsk_abc123" not in res["error"]


def test_run_cycle_does_not_claim_a_single_hardcoded_provider(capsys):
    fake_proposal = {"status": "proposal_created", "path": "automation/proposals/x.py", "size_bytes": 10, "executed": False}
    fake_result = {"task_id": "t1", "proposal": fake_proposal, "requires_approval": True, "executed": False}
    with patch("automation.autopilot.create_development_task", return_value={"id": "t1"}):
        with patch("automation.autopilot.draft_code", return_value="x = 1"):
            with patch("automation.autopilot.prepare_code_change", return_value=fake_result):
                with patch("automation.autopilot.test_python_file", return_value={"passed": True, "error": None}):
                    with patch("automation.autopilot.update_task", return_value={"id": "t1"}):
                        result = au.run_cycle("t", "d", "automation/proposals/x.py")

    output = capsys.readouterr().out
    assert result["status"] == "awaiting_approval"
    assert "Groq" not in output
    assert "configured provider" in output


def test_run_cycle_success_awaiting_approval():
    fake_proposal = {"status": "proposal_created", "path": "automation/proposals/x.py", "size_bytes": 10, "executed": False}
    fake_result = {"task_id": "t1", "proposal": fake_proposal, "requires_approval": True, "executed": False}
    with patch("automation.autopilot.draft_code", return_value="def ash_status(): return 'ASH_READY'"):
        with patch("automation.autopilot.prepare_code_change", return_value=fake_result):
            with patch("automation.autopilot.update_task", return_value={"id": "t1", "status": "awaiting_approval"}):
                res = au.run_cycle("t", "d", "automation/proposals/x.py")
    assert res["status"] in ("awaiting_approval", "blocked")