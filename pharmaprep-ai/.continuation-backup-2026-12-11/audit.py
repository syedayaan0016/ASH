"""Append-only audit trail. No API exposes an edit/delete operation for these rows."""
import json

from sqlalchemy.orm import Session

from app.models import AuditLog


def log_audit(
    db: Session,
    admin_id: int | None,
    action: str,
    target_type: str = "",
    target_id: str | int | None = "",
    details: dict | None = None,
) -> AuditLog:
    entry = AuditLog(
        admin_id=admin_id,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else "",
        details=json.dumps(details or {}, ensure_ascii=False),
    )
    db.add(entry)
    db.flush()
    return entry
