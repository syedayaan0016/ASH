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


@pytest.fixture(autouse=True)
def isolated_runtime_state(tmp_path, monkeypatch):
    """Keep every test away from the repository's real runtime state.

    Tests used to write to automation/state/*.json and memory/profile.json,
    corrupting user data and making results order-dependent. Each test now
    gets a private project-shaped tree. monkeypatch also restores module
    globals that individual tests assign directly.
    """
    state = tmp_path / "automation" / "state"
    proposals = tmp_path / "automation" / "proposals"

    import automation.approval as approval
    import automation.background_dev as background_dev
    import automation.code_generator as code_generator
    import automation.llm_providers as llm_providers
    import automation.safety as safety
    import automation.task_manager as task_manager
    import automation.test_engine as test_engine
    import core.assistant as assistant
    import core.memory as memory
    import providers.llm as provider_llm

    task_file = state / "tasks.json"
    job_file = state / "dev_jobs.json"
    cooldown_file = state / "llm_cooldowns.json"
    original_task_file = task_manager.TASK_FILE

    # task_manager binds path=TASK_FILE as a default argument at import time;
    # patching the module constant alone would not redirect those calls.
    for name in (
        "load_tasks", "save_tasks", "add_task", "update_task", "list_tasks",
        "claim_task", "release_task", "is_task_running", "heartbeat_task",
        "recover_stale_tasks", "desired_status_report",
    ):
        func = getattr(task_manager, name)
        if func.__defaults__:
            monkeypatch.setattr(
                func,
                "__defaults__",
                tuple(task_file if value is original_task_file else value
                      for value in func.__defaults__),
            )

    monkeypatch.setattr(task_manager, "TASK_FILE", task_file)
    monkeypatch.setattr(background_dev, "DEFAULT_TASK_FILE", task_file)
    monkeypatch.setattr(background_dev, "JOB_FILE", job_file)
    monkeypatch.setattr(provider_llm, "COOLDOWN_FILE", cooldown_file)
    monkeypatch.setattr(provider_llm, "_router", None)
    monkeypatch.setattr(llm_providers, "COOLDOWN_FILE", cooldown_file, raising=False)
    monkeypatch.setattr(memory, "PROFILE_FILE", tmp_path / "memory" / "profile.json")
    monkeypatch.setattr(assistant, "MEMORY", str(tmp_path / "memory" / "chat.json"))
    monkeypatch.setattr(assistant, "IDENTITY_FILE", str(tmp_path / "config" / "identity.json"))

    for module in (safety, approval, code_generator):
        monkeypatch.setattr(module, "PROJECT_ROOT", tmp_path)
        monkeypatch.setattr(module, "PROPOSAL_ROOT", proposals)
    monkeypatch.setattr(approval, "STATE_DIR", state)
    monkeypatch.setattr(approval, "STATE_FILE", state / "approvals.json")
    monkeypatch.setenv("ASH_IMAGE_DB", str(state / "images.db"))
    monkeypatch.setenv("ASH_QUOTA_FILE", str(state / "provider_quota.json"))
    monkeypatch.setattr(test_engine, "PROPOSAL_ROOT", proposals)