"""Shared pytest fixtures for ASH tests."""
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def tmp_project(tmp_path):
    """Create a minimal temporary project layout."""
    mem_dir = tmp_path / "memory"
    cfg_dir = tmp_path / "config"
    mem_dir.mkdir()
    cfg_dir.mkdir()
    ident_file = cfg_dir / "identity.json"
    ident_file.write_text(json.dumps({
        "name": "ASH",
        "personality": "p",
        "languages": ["English"],
    }))
    return {
        "root": tmp_path,
        "memory": mem_dir / "chat.json",
        "profile": mem_dir / "profile.json",
        "identity": ident_file,
    }


@pytest.fixture
def cooldown_tmp(tmp_path, monkeypatch):
    """Isolate provider cooldown state."""
    import providers.llm as pl
    import automation.llm_providers as lp
    cooldown_file = tmp_path / "llm_cooldowns.json"
    monkeypatch.setattr(pl, "COOLDOWN_FILE", cooldown_file, raising=False)
    monkeypatch.setattr(lp, "COOLDOWN_FILE", cooldown_file, raising=False)
    return cooldown_file