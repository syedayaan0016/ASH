"""Public platform information and student support requests."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Announcement, SupportTicket
from app.schemas import SupportIn
from app.security import get_current_user

router = APIRouter(prefix="/platform", tags=["platform"])


@router.get("/announcements")
def announcements(db: Session = Depends(get_db)):
    rows = (db.query(Announcement).filter(Announcement.is_active.is_(True))
            .order_by(Announcement.created_at.desc()).limit(5).all())
    return [{"id": a.id, "title": a.title, "body": a.body,
             "created_at": a.created_at.isoformat()} for a in rows]


@router.post("/support", status_code=201)
def support(payload: SupportIn, db: Session = Depends(get_db), user=Depends(get_current_user)):
    ticket = SupportTicket(user_id=user.id, subject=payload.subject, message=payload.message)
    db.add(ticket)
    db.commit()
    return {"id": ticket.id, "status": ticket.status}


@router.get("/health")
def health():
    return {"status": "ok", "service": "pharmaprep-api"}
