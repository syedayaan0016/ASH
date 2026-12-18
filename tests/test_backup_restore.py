"""Tests for scripts/backup_restore.sh (Item D: read-only additive script)."""
from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "backup_restore.sh"


def run_script(*args):
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_backup_check_restore_roundtrip(tmp_path):
    # The script backs up the repo root's memory/ + automation/state/. Back up
    # that real state, then restore into a fresh temp dir and verify structure.
    archive = tmp_path / "ash.tar"
    restored = tmp_path / "restored"

    res = run_script("backup", str(archive))
    assert res.returncode == 0, res.stderr
    assert archive.is_file()

    res = run_script("check", str(archive))
    assert res.returncode == 0, res.stderr

    res = run_script("restore", str(archive), str(restored), "--force")
    assert res.returncode == 0, res.stderr
    assert (restored / "memory" / "chat.json").is_file()
    assert (restored / "automation" / "state" / "provider_quota.json").is_file()
    data = json.loads((restored / "memory" / "chat.json").read_text())
    assert isinstance(data, list)


def test_check_rejects_corrupt_json(tmp_path):
    archive = tmp_path / "bad.tar"
    # Build a tar with one corrupt JSON member.
    import tarfile

    with tarfile.open(archive, "w") as tf:
        info = tarfile.TarInfo(name="memory/chat.json")
        info.size = len(b"{not json")
        tf.addfile(info, io.BytesIO(b"{not json"))

    res = run_script("check", str(archive))
    assert res.returncode != 0, res.stdout
    assert "invalid JSON" in res.stderr or "invalid JSON" in res.stdout


def test_check_rejects_non_tar(tmp_path):
    archive = tmp_path / "not-a-tar.tar"
    archive.write_text("this is not a tar file")
    res = run_script("check", str(archive))
    assert res.returncode != 0, res.stdout


def test_restore_refuses_non_force_over_nonempty(tmp_path):
    archive = tmp_path / "ash.tar"
    run_script("backup", str(archive))
    # Non-empty target (contains the archive itself), no --force,
    # non-interactive stdin -> refuse.
    res = run_script("restore", str(archive), str(tmp_path))
    assert res.returncode != 0, res.stdout
    assert "refusing" in res.stderr or "aborted" in res.stderr.lower()


def test_selftest_passes():
    res = run_script("selftest")
    assert res.returncode == 0, res.stderr
    assert "PASS" in res.stdout
