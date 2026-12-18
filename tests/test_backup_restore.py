"""Tests for scripts/backup_restore.sh (Item D: read-only additive script).

Hermetic: the script is copied into a temporary fixture project with its own
memory/ and automation/state/ directories, so these tests never depend on the
repository's gitignored runtime state (and pass in a clean checkout / CI).
"""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "backup_restore.sh"


def make_project(tmp_path: Path) -> Path:
    """Create a minimal ASH-shaped project with the backup script inside it."""
    project = tmp_path / "ash-fixture"
    (project / "scripts").mkdir(parents=True)
    (project / "memory").mkdir()
    (project / "automation" / "state").mkdir(parents=True)
    shutil.copy2(SCRIPT, project / "scripts" / "backup_restore.sh")
    (project / "memory" / "chat.json").write_text("[]", encoding="utf-8")
    (project / "memory" / "profile.json").write_text(
        '{"enabled": true, "items": []}', encoding="utf-8"
    )
    (project / "automation" / "state" / "provider_quota.json").write_text(
        '{"day": "2026-01-01", "providers": {}}', encoding="utf-8"
    )
    (project / "automation" / "state" / "payments.db").write_bytes(b"fixture")
    return project


def run_script(project: Path, *args):
    return subprocess.run(
        ["bash", str(project / "scripts" / "backup_restore.sh"), *args],
        cwd=project,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_backup_check_restore_roundtrip(tmp_path):
    project = make_project(tmp_path)
    archive = tmp_path / "ash.tar"
    restored = tmp_path / "restored"

    res = run_script(project, "backup", str(archive))
    assert res.returncode == 0, res.stderr
    assert archive.is_file()

    res = run_script(project, "check", str(archive))
    assert res.returncode == 0, res.stderr

    res = run_script(project, "restore", str(archive), str(restored), "--force")
    assert res.returncode == 0, res.stderr
    assert (restored / "memory" / "chat.json").is_file()
    assert (restored / "automation" / "state" / "provider_quota.json").is_file()
    assert json.loads((restored / "memory" / "chat.json").read_text()) == []


def test_backup_excludes_credentials(tmp_path):
    project = make_project(tmp_path)
    (project / ".env").write_text("SECRET=should-never-be-backed-up")
    archive = tmp_path / "ash.tar"
    assert run_script(project, "backup", str(archive)).returncode == 0
    listing = subprocess.run(
        ["tar", "-tf", str(archive)], capture_output=True, text=True, check=True
    ).stdout
    assert ".env" not in listing


def test_check_rejects_corrupt_json(tmp_path):
    archive = tmp_path / "bad.tar"
    with tarfile.open(archive, "w") as tf:
        info = tarfile.TarInfo(name="memory/chat.json")
        payload = b"{not json"
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
    res = run_script(make_project(tmp_path), "check", str(archive))
    assert res.returncode != 0, res.stdout
    assert "invalid JSON" in res.stderr or "invalid JSON" in res.stdout


def test_check_rejects_non_tar(tmp_path):
    archive = tmp_path / "not-a-tar.tar"
    archive.write_text("this is not a tar file")
    res = run_script(make_project(tmp_path), "check", str(archive))
    assert res.returncode != 0, res.stdout


def test_restore_refuses_non_force_over_nonempty(tmp_path):
    project = make_project(tmp_path)
    archive = tmp_path / "ash.tar"
    assert run_script(project, "backup", str(archive)).returncode == 0
    # Non-empty target, no --force, non-interactive stdin -> refuse.
    res = run_script(project, "restore", str(archive), str(project))
    assert res.returncode != 0, res.stdout
    assert "refusing" in res.stderr or "aborted" in res.stderr.lower()


def test_selftest_passes(tmp_path):
    project = make_project(tmp_path)
    res = run_script(project, "selftest")
    assert res.returncode == 0, res.stderr
    assert "PASS" in res.stdout
