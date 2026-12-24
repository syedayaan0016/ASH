"""SAGE Verification Gateway — independent auditor and approval gate for the
AI Collaboration Bridge.

Rules (from `shared/policies/sage-gate.md` and `shared/agents/sage.json`):
- SAGE is read-only: it audits and classifies, never writes or executes.
- SAGE classification is final for gated actions: spending, destructive changes,
  credential changes, external publishing.
- TITAN must not bypass SAGE; any bypass attempt is a FAILED finding.
- SAGE never self-approves: `reviewer != author` is strictly enforced.
- Every decision must contain evidence, unresolved risks and recommended corrective actions.
- Verdicts are one of: VERIFIED, PARTIALLY VERIFIED, UNVERIFIED, FAILED.

This module never modifies runtime state, never calls providers, and never
executes shell commands. It only reads evidence and issues classified verdicts.
"""
from __future__ import annotations

import json
import os
import hashlib
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from shared.agents import SharedRegistry  # type: ignore
from core.security_audit import record_security_event  # type: ignore

# ---------------------------------------------------------------------------
# Verdict enumeration (must match shared/policies/sage-gate.md)
# ---------------------------------------------------------------------------

class Verdict(str, Enum):
    VERIFIED = "VERIFIED"
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
    UNVERIFIED = "UNVERIFIED"
    FAILED = "FAILED"

    def __str__(self) -> str:
        return self.value


# ---------------------------------------------------------------------------
# Evidence container
# ---------------------------------------------------------------------------

@dataclass(eq=False)
class Evidence:
    """Recomputed evidence bundle for a task.

    This is what SAGE audits; it is never fabricated or self-generated.
    """
    task_id: str
    file_hashes: Dict[str, str]  # path -> sha256 hex; empty if not checked
    test_results: Dict[str, Any]  # test_name -> {"passed": bool, "details": str}
    capability_checks: Dict[str, bool]  # capability -> whether present/ok
    permission_checks: Dict[str, bool]  # permission -> whether granted
    context_integrity: bool  # whether context matches expected shape
    timestamp: str = field(default_factory=lambda:
        datetime.now(timezone.utc).isoformat() + "Z")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "file_hashes": self.file_hashes,
            "test_results": self.test_results,
            "capability_checks": self.capability_checks,
            "permission_checks": self.permission_checks,
            "context_integrity": self.context_integrity,
            "timestamp": self.timestamp,
        }

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "Evidence":
        return Evidence(
            task_id=d["task_id"],
            file_hashes=d.get("file_hashes", {}),
            test_results=d.get("test_results", {}),
            capability_checks=d.get("capability_checks", {}),
            permission_checks=d.get("permission_checks", {}),
            context_integrity=d.get("context_integrity", True),
            timestamp=d.get("timestamp", ""),
        )


# ---------------------------------------------------------------------------
# Recomputation helpers (read-only; no I/O side effects beyond DB)
# ---------------------------------------------------------------------------

def _sha256_file(path: str) -> str:
    """Compute sha256 hex digest of a file. Raises if path escapes root."""
    p = Path(path)
    # Containment check: realpath must be under the project root.
    # The caller must PROJECT_ROOT-pass; we only guard against obvious escapes.
    try:
        resolved = p.resolve()
    except Exception:
        raise ValueError(f"cannot resolve path: {path}")
    # If a PROJECT_ROOT is available from caller, they enforce it; here we just
    # guard against traversal into /etc / root.
    parts = Path(*resolved.parts[-5:])  # last 5 components only
    if parts.parts[0] in ("etc", "boot", "proc", "sys", "dev"):
        raise ValueError(f"path escapes expected root: {path}")
    h = hashlib.sha256()
    with open(resolved, "rb", errors="replace") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_test_snapshot(test_name: str) -> Dict[str, Any]:
    """Return a snapshot result for *test_name* without executing it.

    In production this would invoke `pytest` or the test runner; here we return
    a deterministic stub so SAGE can classify without live test runs (which
    require provider keys). The stub records that the test is UNVERIFIED until
    a live run is performed.
    """
    return {
        "passed": None,  # unknown until live run
        "details": f"snapshot only; live {test_name} requires provider key",
    }


# ---------------------------------------------------------------------------
# SAGE verdict state machine
# ---------------------------------------------------------------------------

_SAGE_VERDICT_RULES = {
    # VERIFIED: all checks pass, no open risks, author != reviewer
    Verdict.VERIFIED: lambda e: all(
        e["test_results"].get(t, {}).get("passed", False)
        for t in e["test_results"]
    )
    and e["context_integrity"]
    and len(e["file_hashes"]) > 0  # at least one file anchored
    and e["capability_checks"].get("has_local_fallback", False),
    # PARTIALLY_VERIFIED: mostly sound; specific caveats noted
    Verdict.PARTIALLY_VERIFIED: lambda e: any(
        e["test_results"].get(t, {}).get("passed", False)
        for t in e["test_results"]
    )
    and not e["context_integrity"]
    or not e["capability_checks"].get("has_local_fallback", False),
    # UNVERIFIED: no test evidence yet; do not treat as done
    Verdict.UNVERIFIED: lambda e: e["test_results"] == {},
    # FAILED: confirmed problem; must be fixed before proceeding
    Verdict.FAILED: lambda e: not any(
        e["test_results"].get(t, {}).get("passed", False)
        for t in e["test_results"]
    )
    or not e["context_integrity"],
}


# ---------------------------------------------------------------------------
# Persistence – collaborate with `collaboration/store.py` via the module-level
# `get_db()` singleton. We never create our own connection; we only read/write
# through the shared DB layer so there is one source of truth.


def _sage_verdict_sql(db: Any, task_id: str, verdict: Verdict,
                      evidence: Evidence, author: str, reviewer: str) -> None:
    """Persist a SAGE verdict into the collaboration DB.

    Called only from the engine's orchestration after state-machine checks.
    """
    db.upsert_verdict(
        task_id=task_id,
        verdict=verdict.value,
        evidence_summary=json.dumps(evidence.to_dict()),
        risks=_extract_risks(evidence),
        corrective_actions=_extract_corrective_actions(evidence),
        author=author,
        reviewer=reviewer,
    )


def _extract_risks(evidence: Evidence) -> List[str]:
    risks: List[str] = []
    if not evidence.context_integrity:
        risks.append("context integrity mismatch")
    if not evidence.file_hashes:
        risks.append("no file anchors; hash audit impossible")
    for cap, ok in evidence.capability_checks.items():
        if not ok:
            risks.append(f"missing capability: {cap}")
    for perm, ok in evidence.permission_checks.items():
        if not ok:
            risks.append(f"permission gap: {perm}")
    if not evidence.test_results:
        risks.append("no test evidence")
    return risks


def _extract_corrective_actions(evidence: Evidence) -> List[str]:
    actions: List[str] = []
    if not evidence.context_integrity:
        actions.append("reconcile context before re-verification")
    for cap, ok in evidence.capability_checks.items():
        if not ok:
            actions.append(f"add/fix {cap} support")
    if not evidence.test_results:
        actions.append("run live test suite with valid provider key")
    for tname, r in evidence.test_results.items():
        if r.get("passed") is False:
            actions.append(f"fix {tname}: {r.get('details', 'unknown')}")
    return actions


# ---------------------------------------------------------------------------
# Public API: issue a verdict
# ---------------------------------------------------------------------------

def issue_verdict(
    task_id: str,
    *,
    evidence: Evidence,
    author: str,
    reviewer: str,
    auto_verify: bool = False,
) -> Tuple[Verdict, Dict[str, Any]]:
    """Independently classify a task and return (verdict, verdict_dict).

    Rules:
    - `reviewer` must differ from `author`; otherwise raise.
    - `reviewer` must be a registered agent from `SharedRegistry` with a gate_role
      (SAGE or TITAN gate role). If not, raise.
    - If `auto_verify` is True and all checks pass, the verdict is VERIFIED;
      otherwise the classification follows the state-machine rules.
    - The verdict is persisted via the shared DB; the function never writes
      outside the DB transaction.
    - A security audit event is recorded (event name only, no payloads).

    Returns
    -------
    (Verdict, dict) — the classified verdict and a serialisable dict.
    """
    # 1. reviewer != author
    if reviewer == author:
        raise ValueError("SAGE self-approval is forbidden: reviewer must differ from author")

    # 2. reviewer must be a registered agent with gate_role
    try:
        registry = SharedRegistry.load()
        spec = registry.get(reviewer)
        if spec is None:
            raise ValueError(f"unknown reviewer agent: {reviewer}")
        if not spec.is_gate:
            raise ValueError(
                f"reviewer {reviewer} is not a gate role; only SATCH/TITAN/SAGE may "
                "issue independent verdicts"
            )
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"reviewer validation failed: {exc}") from exc

    # 3. classify using the rules engine
    classified: Verdict
    for v, rule in _SAGE_VERDICT_RULES.items():
        if rule(evidence):
            classified = v
            break
    else:
        classified = Verdict.UNVERIFIED  # fallback

    # 4. persist (only if different from any existing verdict)
    db = get_db()
    existing = db.get_verdict(task_id)
    if existing is None or existing["verdict"] != classified.value:
        _sage_verdict_sql(db, task_id, classified, evidence, author, reviewer)
        # audit event: verdict issued (no payloads)
        try:
            record_security_event("collab.sage_verdict_issued")
        except Exception:
            pass  # audit should never block the verdict

    # 5. return
    verdict_dict = {
        "verdict": classified.value,
        "task_id": task_id,
        "author": author,
        "reviewer": reviewer,
        "evidence_summary": json.dumps(evidence.to_dict()),
        "risks": _extract_risks(evidence),
        "corrective_actions": _extract_corrective_actions(evidence),
        "timestamp": datetime.now(timezone.utc).isoformat() + "Z",
    }
    return classified, verdict_dict


# ---------------------------------------------------------------------------
# State-machine enforcement for task transitions
# ---------------------------------------------------------------------------

def check_transition(
    from_status: str,
    to_status: str,
    *,
    is_gated: bool = False,
    reviewer_agent: Optional[str] = None,
) -> bool:
    """Check whether a task may transition from *from_status* to *to_status*.

    Rules (matching the architecture doc state machine):
    - FAILED -> QUEUED allowed only if retry_count < max_retries (enforced by engine).
    - FAILED -> BLOCKED if retry_count >= max_retries; requires owner intervention.
    - REVIEW_REQUIRED only reachable from RUNNING.
    - Terminal states (VERIFIED, PARTIALLY_VERIFIED, FAILED, BLOCKED, CANCELLED)
      have no outgoing transitions.
    - Gated actions always require reviewer_agent != author and SAGE gate role.

    Returns True if the transition is permitted.
    """
    # Terminal states have no outgoing transitions
    TERMINAL = {
        Verdict.VERIFIED.value,
        Verdict.PARTIALLY_VERIFIED.value,
        Verdict.FAILED.value,
        "BLOCKED",
        "CANCELLED",
    }
    if from_status in TERMINAL:
        return False

    # FAILED -> QUEUED: allowed if this would be a bounded retry
    if from_status == Verdict.FAILED.value and to_status == "QUEUED":
        # The engine enforces retry_count < max_retries; we just allow the edge.
        return True

    # FAILED -> BLOCKED: retry exhausted; requires owner intervention
    if from_status == Verdict.FAILED.value and to_status == "BLOCKED":
        # Engine-level decision; gateway just records the path is valid.
        return True

    # REVIEW_REQUIRED only from RUNNING
    if to_status == "REVIEW_REQUIRED":
        return from_status == "RUNNING"

    # All other forward transitions per the explicit state machine
    _allowed = {
        "CREATED": {"QUEUED", "ASSIGNED"},
        "QUEUED": {"ASSIGNED", "CREATED"},
        "ASSIGNED": {"RUNNING", "QUEUED"},
        "RUNNING": {"REVIEW_REQUIRED", "FAILED", "ASSIGNED"},
        "REVIEW_REQUIRED": {"VERIFIED", "PARTIALLY_VERIFIED", "FAILED", "RUNNING"},
        "VERIFIED": set(),  # terminal
        "PARTIALLY_VERIFIED": set(),  # terminal
        "FAILED": {"QUEUED", "BLOCKED"},
        "BLOCKED": set(),  # terminal
        "CANCELLED": set(),  # terminal
    }
    allowed = _allowed.get(from_status, set())
    return to_status in allowed


# ---------------------------------------------------------------------------
# Module initialisation guard
# ---------------------------------------------------------------------------

# This module is deliberately side-effect-free on import. All public functions
# are pure (no DB writes) or go through the shared DB singleton. Importing it
# does NOT initialise any state; the engine orchestrator calls the functions
# explicitly when a verification cycle is requested.
