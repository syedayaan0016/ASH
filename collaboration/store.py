"""Persistent collaboration memory for the AI Collaboration Bridge.

Uses a single SQLite database (default: `automation/state/collaboration.db`,
overridable via `ASH_COLLABORATION_DB` environment variable) with ACID
guarantees. All tables are versioned; migrations are additive and zero-dependency.

Schema versioning is via `PRAGMA user_version`. The default schema version is 1;
future versions add tables/columns only and preserve downgrade compatibility.

Inherits zero-secrets policy: redact_mapping() must be called on any payload
before inserting it into the DB.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# DB path resolution
# ---------------------------------------------------------------------------

DEFAULT_DB_NAME = "collaboration.db"
# Default location: assistant memory parent (e.g. .../memory/) so that
# tests/conftest.py can override MEMORY path and automatically isolate this DB.
_FALLBACK_BASE = Path(__file__).resolve().parents[3] / "automation" / "state"
# Fallback to cwd if the default dir does not exist yet.
_FALLBACK_BASE = _FALLBACK_BASE or Path.cwd() / "automation" / "state"

_db_path: Optional[Path] = None


def database_path(env_override: Optional[str] = None) -> Path:
    """Return the path to the collaboration SQLite DB.

    Priority:
    1. *env_override* path (absolute or relative to cwd).
    2. ``ASH_COLLABORATION_DB`` environment variable.
    3. ``core.assistant.MEMORY`` parent / ``automation/state``.
    4. ``automation/state`` cwd-relative.

    Env/explicit overrides are resolved dynamically (no global cache) so tests
    and per-process isolation stay correct.
    """
    # 1. explicit env override
    if env_override:
        p = Path(env_override)
        if not p.is_absolute():
            p = Path.cwd() / p
        return p

    # 2. ASH_COLLABORATION_DB env var
    env_var = os.environ.get("ASH_COLLABORATION_DB")
    if env_var:
        return Path(env_var)

    # 3. fallback: assistant memory parent
    try:
        from core.assistant import MEMORY  # type: ignore
        mem_parent = Path(MEMORY).parent
        if mem_parent.is_dir():
            return mem_parent / DEFAULT_DB_NAME
    except Exception:
        pass

    # 4. last resort
    return _FALLBACK_BASE / DEFAULT_DB_NAME


# ---------------------------------------------------------------------------
# Helpers: open / ensure schema / migration
# -------------------------------------------------------------------------__

_SCHEMA_VERSION = 1

_SCHEMA_SQL_V1 = """
PRAGMA user_version = 1;

-- agent registry (one row per registered specialist)
CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY,
    specialization TEXT NOT NULL,
    harness TEXT NOT NULL,
    capabilities TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- collaboration tasks (one row per task/delegation attempt)
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    sender_agent TEXT NOT NULL,
    recipient_agent TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'CREATED'
        CHECK(status IN ('CREATED','QUEUED','ASSIGNED','RUNNING','REVIEW_REQUIRED','VERIFIED','PARTIALLY_VERIFIED','FAILED','BLOCKED','CANCELLED')),
    instructions TEXT,
    expected_deliverables TEXT NOT NULL DEFAULT '[]',
    evidence_refs TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0 CHECK(retry_count >= 0),
    max_retries INTEGER NOT NULL DEFAULT 3 CHECK(max_retries >= 0),
    is_gated INTEGER NOT NULL DEFAULT 0
);

-- message archive (persisted versioned messages)
CREATE TABLE IF NOT EXISTS messages (
    msg_id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    direction TEXT NOT NULL CHECK(direction IN ('out','in')),
    sender TEXT,
    recipient TEXT,
    msg_type TEXT NOT NULL,
    payload TEXT NOT NULL,           -- canonical JSON (secrets redacted)
    created_at TEXT NOT NULL
);

-- SAGE verdicts (independent classification)
CREATE TABLE IF NOT EXISTS sage_verdicts (
    verdict_id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK(verdict IN ('VERIFIED','PARTIALLY_VERIFIED','UNVERIFIED','FAILED')),
    evidence_summary TEXT,
    risks TEXT NOT NULL DEFAULT '[]',
    corrective_actions TEXT NOT NULL DEFAULT '[]',
    author TEXT NOT NULL,            -- who produced the evidence
    reviewer TEXT NOT NULL,          -- independent SAGE reviewer
    created_at TEXT NOT NULL,
    CHECK(author != reviewer),
    UNIQUE(task_id, author, reviewer)
);

-- usage ledger (per-task resource tracking)
CREATE TABLE IF NOT EXISTS usage_log (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    kind TEXT NOT NULL,              -- e.g. 'provider_call', 'local_exec', 'verdict'
    provider_model TEXT,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    wall_clock_ms INTEGER NOT NULL DEFAULT 0,
    success INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

-- index for fast task + status lookups
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, updated_at);
CREATE INDEX IF NOT EXISTS idx_messages_task ON messages(task_id);
CREATE INDEX IF NOT EXISTS idx_svd_task ON sage_verdicts(task_id);
"""

# ---------------------------------------------------------------------------
# DB wrapper
# ---------------------------------------------------------------------------

class CollaborationDB:
    """Thin ACID wrapper around the collaboration SQLite DB."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # ensure private directory
        try:
            os.chmod(str(self._db_path.parent), 0o700)
        except OSError:
            pass
        self._conn: Optional[sqlite3.Connection] = None
        self._open()

    def _open(self) -> None:
        # Symlink rejection / private-path hardening.
        if self._db_path.exists() and self._db_path.is_symlink():
            raise ValueError(f"refusing to open symlinked DB path: {self._db_path}")
        parent = self._db_path.parent
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(str(parent), 0o700)
        except OSError:
            pass
        self._conn = sqlite3.connect(str(self._db_path), timeout=30, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=30000")
        self._conn.execute("PRAGMA foreign_keys=ON")
        # Run V1 schema if user_version is still at default 0
        if self._conn.execute("PRAGMA user_version").fetchone()[0] == 0:
            self._conn.executescript(_SCHEMA_SQL_V1)
            self._conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        self._conn.commit()
        try:
            if self._db_path.exists() and not self._db_path.is_symlink():
                os.chmod(str(self._db_path), 0o600)
        except OSError:
            pass

    # -------------------------------------------------------------------
    # Agent registry operations
    # -------------------------------------------------------------------

    def upsert_agent(
        self,
        agent_id: str,
        specialization: str,
        harness: str,
        capabilities: List[str],
        enabled: bool = True,
    ) -> None:
        """Insert or update a specialist agent in the registry."""
        now = __import__("datetime").datetime.utcnow().isoformat() + "Z"
        self._conn.execute(
            """
            INSERT INTO agents (agent_id, specialization, harness, capabilities, enabled, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(agent_id) DO UPDATE SET
                specialization = excluded.specialization,
                harness = excluded.harness,
                capabilities = excluded.capabilities,
                enabled = excluded.enabled,
                updated_at = excluded.updated_at
            """,
            (agent_id, specialization, harness, json.dumps(capabilities), int(enabled), now, now),
        )
        self._conn.commit()

    def get_agent(self, agent_id: str) -> Optional[Dict[str, Any]]:
        """Return agent registry row or None."""
        row = self._conn.execute(
            "SELECT agent_id, specialization, harness, capabilities, enabled, created_at, updated_at FROM agents WHERE agent_id = ?",
            (agent_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "agent_id": row[0],
            "specialization": row[1],
            "harness": row[2],
            "capabilities": json.loads(row[3]),
            "enabled": bool(row[4]),
            "created_at": row[5],
            "updated_at": row[6],
        }

    # -------------------------------------------------------------------
    # Task lifecycle operations
    # -------------------------------------------------------------------

    def create_task(
        self,
        task_id: str,
        conversation_id: str,
        sender_agent: str,
        recipient_agent: str,
        instructions: Optional[str] = None,
        expected_deliverables: Optional[List[str]] = None,
        evidence_refs: Optional[List[str]] = None,
        max_retries: int = 3,
        is_gated: bool = False,
    ) -> Dict[str, Any]:
        """Create a new task record; returns the row dict."""
        now = __import__("datetime").datetime.utcnow().isoformat() + "Z"
        ed = expected_deliverables or []
        er = evidence_refs or []
        self._conn.execute(
            """
            INSERT INTO tasks
                (task_id, conversation_id, sender_agent, recipient_agent,
                 status, instructions, expected_deliverables, evidence_refs,
                 created_at, updated_at, retry_count, max_retries, is_gated)
            VALUES
                (?, ?, ?, ?, 'CREATED', ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                task_id,
                conversation_id,
                sender_agent,
                recipient_agent,
                instructions,
                json.dumps(ed),
                json.dumps(er),
                now,
                now,
                max_retries,
                int(is_gated),
            ),
        )
        self._conn.commit()
        return self.task_by_id(task_id)

    def task_by_id(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Return task row or None."""
        row = self._conn.execute(
            """
            SELECT task_id, conversation_id, sender_agent, recipient_agent,
                   status, instructions, expected_deliverables, evidence_refs,
                   created_at, updated_at, completed_at, retry_count, max_retries, is_gated
            FROM tasks WHERE task_id = ?
            """,
            (task_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "task_id": row[0],
            "conversation_id": row[1],
            "sender_agent": row[2],
            "recipient_agent": row[3],
            "status": row[4],
            "instructions": row[5],
            "expected_deliverables": json.loads(row[6]) if row[6] else [],
            "evidence_refs": json.loads(row[7]) if row[7] else [],
            "created_at": row[8],
            "updated_at": row[9],
            "completed_at": row[10],
            "retry_count": row[11],
            "max_retries": row[12],
            "is_gated": bool(row[13]),
        }

    def update_status(
        self, task_id: str, status: str, retry_count: int = 0
    ) -> None:
        """Move a task to a new status; enforce state-machine guards at engine level."""
        now = __import__("datetime").datetime.utcnow().isoformat() + "Z"
        self._conn.execute(
            """
            UPDATE tasks
                SET status = ?, updated_at = ?, retry_count = ?
            WHERE task_id = ?
            """,
            (status, now, retry_count, task_id),
        )
        self._conn.commit()

    def set_completed(self, task_id: str, completed_at: str) -> None:
        # No COMPLETED task status exists in the protocol state machine;
        # a finished implementation awaits independent review.
        self._conn.execute(
            "UPDATE tasks SET status = 'REVIEW_REQUIRED', completed_at = ? WHERE task_id = ?",
            (completed_at, task_id),
        )
        self._conn.commit()

    # -------------------------------------------------------------------
    # Message archive operations
    # -------------------------------------------------------------------

    def insert_message(
        self,
        task_id: str,
        direction: str,
        sender: Optional[str],
        recipient: Optional[str],
        msg_type: str,
        payload_json: str,  # already redacted via redact_mapping
    ) -> int:
        """Insert a message into the archive; returns the auto-generated msg_id."""
        now = __import__("datetime").datetime.utcnow().isoformat() + "Z"
        cur = self._conn.execute(
            """
            INSERT INTO messages (task_id, direction, sender, recipient, msg_type, payload, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (task_id, direction, sender, recipient, msg_type, payload_json, now),
        )
        self._conn.commit()
        return cur.lastrowid

    def messages_for_task(self, task_id: str) -> List[Dict[str, Any]]:
        """Return all messages for a task, newest first."""
        rows = self._conn.execute(
            """
            SELECT msg_id, direction, sender, recipient, msg_type, payload, created_at
            FROM messages WHERE task_id = ?
            ORDER BY msg_id DESC
            """,
            (task_id,),
        ).fetchall()
        result: List[Dict[str, Any]] = []
        for r in rows:
            try:
                payload = json.loads(r[5]) if r[5] else {}
            except (json.JSONDecodeError, TypeError):
                payload = {}
            result.append(
                {
                    "msg_id": r[0],
                    "direction": r[1],
                    "sender": r[2],
                    "recipient": r[3],
                    "msg_type": r[4],
                    "payload": payload,
                    "created_at": r[6],
                }
            )
        return result

    # -------------------------------------------------------------------
    # SAGE verdict operations
    # -------------------------------------------------------------------

    def upsert_verdict(
        self,
        task_id: str,
        verdict: str,
        evidence_summary: str,
        risks: List[str],
        corrective_actions: List[str],
        author: str,
        reviewer: str,
    ) -> None:
        """Record an independent SAGE verdict for a task."""
        now = __import__("datetime").datetime.utcnow().isoformat() + "Z"
        risks_json = json.dumps(risks)
        corrective_json = json.dumps(corrective_actions)
        self._conn.execute(
            """
            INSERT INTO sage_verdicts
                (task_id, verdict, evidence_summary, risks, corrective_actions,
                 author, reviewer, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(task_id, author, reviewer) DO UPDATE SET
                verdict = excluded.verdict,
                evidence_summary = excluded.evidence_summary,
                risks = excluded.risks,
                corrective_actions = excluded.corrective_actions,
                created_at = excluded.created_at
            """,
            (
                task_id,
                verdict,
                evidence_summary,
                risks_json,
                corrective_json,
                author,
                reviewer,
                now,
            ),
        )
        self._conn.commit()

    def get_verdict(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Return the most recent SAGE verdict for a task, or None."""
        row = self._conn.execute(
            """
            SELECT verdict, evidence_summary, risks, corrective_actions,
                   author, reviewer, created_at
            FROM sage_verdicts
            WHERE task_id = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (task_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "verdict": row[0],
            "evidence_summary": row[1],
            "risks": json.loads(row[2]) if row[2] else [],
            "corrective_actions": json.loads(row[3]) if row[3] else [],
            "author": row[4],
            "reviewer": row[5],
            "created_at": row[6],
        }

    # -------------------------------------------------------------------
    # Usage ledger operations
    # -------------------------------------------------------------------

    def log_usage(
        self,
        task_id: str,
        kind: str,
        provider_model: Optional[str] = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        wall_clock_ms: int = 0,
        success: bool = True,
    ) -> None:
        """Record a resource-usage event for a task."""
        now = __import__("datetime").datetime.utcnow().isoformat() + "Z"
        self._conn.execute(
            """
            INSERT INTO usage_log
                (task_id, kind, provider_model, input_tokens, output_tokens,
                 wall_clock_ms, success, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (task_id, kind, provider_model, input_tokens, output_tokens,
             wall_clock_ms, int(success), now),
        )
        self._conn.commit()

    # -------------------------------------------------------------------
    # Convenience: close
    # -------------------------------------------------------------------

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


# ---------------------------------------------------------------------------
# Module-level singleton (lazy; created on first use)
# -------------------------------------------------------------------------__

_db_instance: Optional[CollaborationDB] = None
_db_instance_path: Optional[Path] = None


def get_db() -> CollaborationDB:
    """Return the module-level CollaborationDB instance, initialising it.

    Re-initialises when the resolved DB path changes (e.g. tests set
    ASH_COLLABORATION_DB).
    """
    global _db_instance, _db_instance_path
    db_path = database_path()
    if _db_instance is None or _db_instance_path != db_path:
        if _db_instance is not None:
            _db_instance.close()
        _db_instance = CollaborationDB(db_path)
        _db_instance_path = db_path
    return _db_instance


def close_db() -> None:
    global _db_instance, _db_instance_path
    if _db_instance is not None:
        _db_instance.close()
        _db_instance = None
        _db_instance_path = None