"""Append-only audit helpers shared by SQLite and SQLAlchemy service paths."""
from __future__ import annotations

import json
import secrets


def log(conn, actor, action: str, target_type: str = "", target_id: str = "", detail: str = ""):
    actor_id = actor["id"] if "id" in actor.keys() else "system"
    actor_role = actor["role"] if "role" in actor.keys() else "system"
    conn.execute(
        """INSERT INTO audit_logs(id,actor_id,actor_role,action,target_type,target_id,detail,created_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        ("aud_" + secrets.token_hex(9), str(actor_id),
         str(actor_role), action, target_type, str(target_id), str(detail),
         __import__("app.security", fromlist=["iso"]).iso()),
    )


try:
    from sqlalchemy.orm import Session
    from app.models import AuditLog
except ImportError:
    Session = object  # type: ignore[misc,assignment]
    AuditLog = None


def log_audit(db: Session, admin_id: int | None, action: str, target_type: str = "",
              target_id: str | int | None = "", details: dict | None = None):
    if AuditLog is None:
        raise RuntimeError("SQLAlchemy production dependencies are unavailable")
    entry = AuditLog(admin_id=admin_id, action=action, target_type=target_type,
                     target_id=str(target_id) if target_id is not None else "",
                     details=json.dumps(details or {}, ensure_ascii=False))
    db.add(entry)
    db.flush()
    return entry
