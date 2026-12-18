"""Tests for additive local-AI resource helpers (Item B: advisory only)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import providers.llm as pl


def test_read_meminfo_parses_kb_values(tmp_path):
    meminfo = (
        "MemTotal:       8176452 kB\n"
        "MemAvailable:   4211234 kB\n"
        "MemFree:        1234 kB\n"
    )
    path = tmp_path / "meminfo"
    path.write_text(meminfo)
    info = pl._read_meminfo(path)
    assert info["MemTotal"] == 8176452
    assert info["MemAvailable"] == 4211234
    assert info["MemFree"] == 1234


def test_read_meminfo_missing_file_returns_empty(tmp_path):
    assert pl._read_meminfo(tmp_path / "does-not-exist") == {}


def test_resource_snapshot_structure():
    snapshot = pl.local_resource_snapshot()
    assert set(snapshot) >= {
        "platform", "mem_total_kb", "mem_available_kb",
        "mem_total_gb", "mem_available_gb",
    }
    assert snapshot["platform"] == pl.platform.system()
    if snapshot["mem_total_kb"] is not None:
        assert snapshot["mem_total_gb"] == round(
            snapshot["mem_total_kb"] / (1024 * 1024), 2
        )


def test_ram_aware_model_picks_largest_that_fits():
    models = ["llama3.2:1b", "llama3.2:8b", "llama3.1:70b"]
    assert pl.ram_aware_model(models, max_ram_mb=8000) == "llama3.2:8b"
    assert pl.ram_aware_model(models, max_ram_mb=500) is None
    assert pl.ram_aware_model(models, max_ram_mb=None) is None


def test_ram_aware_model_unknown_size_skipped():
    # A name with no size hint cannot be verified to fit under a hard cap.
    assert pl.ram_aware_model(["weird-model-name"], max_ram_mb=4000) is None


def test_local_max_ram_mb_env(monkeypatch):
    monkeypatch.setenv("ASH_LOCAL_MAX_RAM_MB", "4096")
    assert pl.local_max_ram_mb() == 4096
    monkeypatch.delenv("ASH_LOCAL_MAX_RAM_MB", raising=False)
    assert pl.local_max_ram_mb() is None


def test_local_max_ram_mb_invalid_ignored(monkeypatch, caplog):
    monkeypatch.setenv("ASH_LOCAL_MAX_RAM_MB", "not-a-number")
    assert pl.local_max_ram_mb() is None
    monkeypatch.setenv("ASH_LOCAL_MAX_RAM_MB", "0")
    assert pl.local_max_ram_mb() is None
    messages = [r.getMessage() for r in caplog.records]
    assert any("Ignoring invalid integer env" in m for m in messages)
    assert any("Ignoring non-positive integer env" in m for m in messages)


def test_local_preferred_model_env(monkeypatch):
    monkeypatch.setenv("ASH_LOCAL_MODEL", "llama3.2:8b")
    assert pl.local_preferred_model() == "llama3.2:8b"
    monkeypatch.delenv("ASH_LOCAL_MODEL", raising=False)
    assert pl.local_preferred_model() is None


def test_env_unset_no_behavior_change(monkeypatch):
    """Unset env vars leave every helper at its default (None/empty)."""
    for var in ("ASH_LOCAL_MAX_RAM_MB", "ASH_LOCAL_MODEL"):
        monkeypatch.delenv(var, raising=False)
        assert pl.local_max_ram_mb() is None
        assert pl.local_preferred_model() is None
        assert pl.ram_aware_model(["llama3.2:8b"], max_ram_mb=None) is None
