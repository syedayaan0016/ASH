"""Tests for the ASH background developer CLI."""
import json
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import automation.background_dev as bd
import dev


def test_recover_command_passes_flags(monkeypatch, capsys):
    with patch.object(dev, "recover_orphaned_job", return_value={"status": "recovered"}) as mocked:
        monkeypatch.setattr(
            sys, "argv",
            ["dev.py", "recover", "job1", "--allow-unknown-owner", "--reason", "manual"],
        )
        dev.main()

    mocked.assert_called_once_with(
        "job1", allow_unknown_owner=True, reason="manual"
    )
    assert json.loads(capsys.readouterr().out)["status"] == "recovered"


def test_recover_command_defaults_to_safe_recovery(monkeypatch):
    with patch.object(
        dev, "recover_orphaned_job",
        return_value={"status": "skipped_unknown_ownership"},
    ) as mocked:
        monkeypatch.setattr(sys, "argv", ["dev.py", "recover", "job1"])
        dev.main()

    mocked.assert_called_once_with("job1", allow_unknown_owner=False, reason=None)


def test_demo_runs_offline_without_touching_state(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["dev.py", "demo"])
    dev.main()

    output = capsys.readouterr().out
    assert "ASH CAPABILITY DEMO" in output
    assert "[4/5] Owner verification and orphan recovery" in output
    assert "Demo complete" in output


def test_apply_command_forwards_proposal(monkeypatch, capsys):
    with patch.object(
        dev, "apply_approved_proposal", return_value={"status": "applied"}
    ) as mocked:
        monkeypatch.setattr(
            sys, "argv", ["dev.py", "apply", "automation/proposals/x.py"]
        )
        dev.main()

    mocked.assert_called_once_with("automation/proposals/x.py")
    assert json.loads(capsys.readouterr().out)["status"] == "applied"


def test_state_command_prints_machine_readable_json(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["dev.py", "state", "--json"])
    dev.main()

    data = json.loads(capsys.readouterr().out)
    for key in ("jobs", "tasks", "workers", "providers", "available_providers"):
        assert key in data
    assert set(data["divergences"]) == {"tasks", "jobs"}


def test_recover_command_reconciles_linked_task(tmp_path, monkeypatch, capsys):
    job_file = tmp_path / "dev_jobs.json"
    task_file = tmp_path / "tasks.json"
    monkeypatch.setattr(bd, "JOB_FILE", job_file)
    monkeypatch.setattr(bd, "DEFAULT_TASK_FILE", task_file)

    job_id = "cli-job"
    owner = {"pid": 99999999, "proc_start": "1", "nonce": "cli-nonce"}
    bd._save_jobs({
        job_id: {
            "id": job_id,
            "title": "cli-task",
            "status": "running",
            "task_id": "cli-task-1",
            "owner": owner,
            "started_at": "2000-01-01T00:00:00+00:00",
            "updated_at": "2000-01-01T00:00:00+00:00",
        }
    }, job_file=job_file)
    task_file.write_text(json.dumps([{
        "id": "cli-task-1",
        "status": "in_progress",
        "active_job_id": job_id,
        "active_owner_nonce": "cli-nonce",
        "created_at": "2000-01-01T00:00:00+00:00",
        "updated_at": "2000-01-01T00:00:00+00:00",
    }]), encoding="utf-8")

    monkeypatch.setattr(sys, "argv", ["dev.py", "recover", job_id])
    dev.main()

    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "recovered"
    assert result["task"]["status"] == "reconciled"
    assert bd._load_jobs(job_file)[job_id]["status"] == "failed"
    tasks = json.loads(task_file.read_text(encoding="utf-8"))
    assert tasks[0]["status"] == "blocked"
    assert tasks[0]["recovery_id"] == result["recovery_id"]
