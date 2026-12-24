"""ASH AI Collaboration Bridge — core package.

Provides the Agent Registry, Provider Adapter Layer, Collaboration Orchestrator,
Agent Communication Protocol, Local Execution Gateway, SAGE Verification Gateway,
Persistent Collaboration Memory and ASH Collaboration Interface.

Phase 2 initialisation: exposes protocol, store, registry and provider layers.
Full engine, gateway and sage are available on explicit import to avoid
circular dependencies at package load time.

Example safe import pattern:
    from collaboration.protocol import build_message, validate_envelope
    from collaboration.store import get_db, CollaborationDB
    from collaboration.registry import agent_capability_view, all_agents_view
    from collaboration.sage import issue_verdict, Verdict, Evidence
    from collaboration.gateway import execute, Capability, read_file, lint_code
    from collaboration.providers import chat, available_providers, provider_status
    from collaboration.api import create_task, submit_verdict, task_status
"""

from __future__ import annotations

import json
from pathlib import Path

__version__ = "1.0.1"

# --- Explicit lazy-import guard ----------------------------------------------
# Do NOT import engine/gateway/sage at module init — they import from each
# other and create circular dependencies. Import them explicitly when ready.
# ---------------------------------------------------------------------------

# Public API surface (safe to import at package level):
# - protocol: validate_envelope, canonical_json, build_message, MessageType, TaskStatus
# - store: get_db, CollaborationDB, insert_message, task_by_id, task_status, messages_for_task
# - registry: agent_capability_view, all_agents_view, is_gate_role, SharedRegistry
# - providers: chat, available_providers, provider_status, ProviderRequest, ProviderResponse
# - api: create_task, submit_verdict, task_status, agent_view, all_agents, safe_json, validate_message_envelope
# - sage: issue_verdict, Verdict, Evidence (available after Phase 2 code is deployed)

# The following are deliberately NOT top-level names to prevent accidental
# import-time circular dependencies. Import them explicitly:
#   from collaboration import engine
#   from collaboration import gateway
#   from collaboration import sage

# ---------------------------------------------------------------------------
# Convenience: ensure the collaboration DB directory exists on first import
# ---------------------------------------------------------------------------

def _ensure_collab_dir() -> None:
    """Create the default collaboration DB parent directory if it does not exist."""
    from core.assistant import MEMORY  # type: ignore
    parent = Path(MEMORY).parent
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)


# Run once at import time (idempotent)
_ensure_collab_dir()
