"""Administrative APIs with backend role enforcement and audited mutations."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    Announcement, AuditLog, Document, FreeGrant, Payment, PaymentStatus, PlanType, PromoCode,
    Refund, Role, Subscription, SubscriptionStatus, SupportTicket, UsageRecord, User,
)
from app.schemas import (
    AnnouncementIn, AuditOut, ConfigOut, ConfigPatch, GrantIn, PaymentOut, PromoIn, PromoOut,
    RefundIn, RoleChangeIn, UserAdminOut, UserPatch,
)
from app.security import admin_only, get_current_user, require_roles, super_admin_only, support_only
from app.services import subscription as subs
from app.services.audit import log_audit
from app.services.payments import GatewayUnavailable, get_payment_provider

router = APIRouter(prefix="/admin", tags=["admin"])


def _audit_list(db: Session, admin_id: int, action: str, target_type: str, target_id, details=None):
    log_audit(db, admin_id, action, target_type, target_id, details)


@router.get("/overview")
def overview(days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db),
             admin=Depends(support_only)):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    now = datetime.now(timezone.utc)
    active_filter = or_(Subscription.expires_at.is_(None), Subscription.expires_at > now)
    count = lambda q: int(q.scalar() or 0)
    result = {
        "range_days": days,
        "total_users": count(db.query(func.count(User.id))),
        "new_users": count(db.query(func.count(User.id)).filter(User.created_at >= since)),
        "active_subscriptions": count(
            db.query(func.count(Subscription.id)).filter(
                Subscription.status == SubscriptionStatus.active, active_filter)),
        "expired_subscriptions": count(
            db.query(func.count(Subscription.id)).filter(
                Subscription.status == SubscriptionStatus.expired)),
        "free_subscriptions": count(
            db.query(func.count(Subscription.id)).filter(
                Subscription.status == SubscriptionStatus.active,
                Subscription.plan_type == PlanType.free, active_filter)),
        "paid_subscriptions": count(
            db.query(func.count(Subscription.id)).filter(
                Subscription.plan_type == PlanType.paid)),
        "successful_payments": count(
            db.query(func.count(Payment.id)).filter(
                Payment.status == PaymentStatus.captured, Payment.created_at >= since)),
        "failed_payments": count(
            db.query(func.count(Payment.id)).filter(
                Payment.status == PaymentStatus.failed, Payment.created_at >= since)),
        "refund_total": float(db.query(func.coalesce(func.sum(Refund.amount), 0))
                              .filter(Refund.created_at >= since).scalar() or 0),
        "revenue": float(db.query(func.coalesce(func.sum(Payment.amount), 0))
                         .filter(Payment.status == PaymentStatus.captured,
                                 Payment.created_at >= since).scalar() or 0),
        "renewals": count(db.query(func.count(Subscription.id)).filter(
            Subscription.source == "renewal", Subscription.created_at >= since)),
        "ai_generations": count(db.query(func.count(UsageRecord.id)).filter(
            UsageRecord.action == "answers.generated", UsageRecord.created_at >= since)),
        "uploads": count(db.query(func.count(UsageRecord.id)).filter(
            UsageRecord.action == "document.uploaded", UsageRecord.created_at >= since)),
        "exports": count(db.query(func.count(UsageRecord.id)).filter(
            UsageRecord.action == "document.exported", UsageRecord.created_at >= since)),
        "active_users_7d": count(db.query(func.count(User.id)).filter(
            User.last_login_at >= datetime.now(timezone.utc) - timedelta(days=7))),
        "health": "operational",
    }
    bucket = since
    series = []
    for _ in range(min(days, 12)):
        nxt = bucket + timedelta(days=max(1, days // 12))
        series.append({
            "date": bucket.date().isoformat(),
            "registrations": count(db.query(func.count(User.id)).filter(
                User.created_at >= bucket, User.created_at < nxt)),
            "uploads": count(db.query(func.count(UsageRecord.id)).filter(
                UsageRecord.action == "document.uploaded",
                UsageRecord.created_at >= bucket, UsageRecord.created_at < nxt)),
        })
        bucket = nxt
    result["series"] = series
    return result


@router.get("/users")
def list_users(search: str = "", role: str = "", status: str = "", skip: int = 0,
               limit: int = Query(50, le=200), db: Session = Depends(get_db),
               admin=Depends(support_only)):
    query = db.query(User)
    if search:
        like = f"%{search}%"
        query = query.filter(or_(User.full_name.ilike(like), User.email.ilike(like),
                                 User.student_id.ilike(like)))
    if role:
        query = query.filter(User.role == role)
    if status == "active":
        query = query.filter(User.is_active.is_(True))
    elif status == "suspended":
        query = query.filter(User.is_active.is_(False))
    total = query.count()
    rows = query.order_by(User.created_at.desc()).offset(skip).limit(limit).all()
    return {
        "total": total,
        "users": [
            {
                **UserAdminOut.model_validate(u).model_dump(mode="json"),
                "subscription": (
                    subs.active_subscription(db, u.id).plan_type.value
                    if subs.active_subscription(db, u.id) else "none"
                ),
            }
            for u in rows
        ],
    }


@router.get("/users/{user_id}")
def get_user(user_id: int, db: Session = Depends(get_db), admin=Depends(support_only)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return {
        "user": UserAdminOut.model_validate(user).model_dump(mode="json"),
        "subscriptions": [s.plan_type.value + "/" + s.status.value for s in
                          db.query(Subscription).filter(Subscription.user_id == user_id).all()],
        "documents": db.query(func.count(Document.id)).filter(Document.user_id == user_id).scalar(),
        "payments": db.query(func.count(Payment.id)).filter(Payment.user_id == user_id).scalar(),
        "tickets": [
            {"subject": t.subject, "message": t.message, "status": t.status,
             "created_at": t.created_at.isoformat()}
            for t in db.query(SupportTicket).filter(SupportTicket.user_id == user_id).all()
        ],
    }


@router.patch("/users/{user_id}")
def patch_user(user_id: int, payload: UserPatch, db: Session = Depends(get_db),
               admin=Depends(admin_only)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    data = payload.model_dump(exclude_unset=True)
    if "role" in data and admin.role != Role.super_admin:
        raise HTTPException(status_code=403, detail="Only a Super Admin may change roles")
    for key, value in data.items():
        setattr(user, key, value)
    _audit_list(db, admin.id, "user.updated", "user", user_id, data)
    db.commit()
    return UserAdminOut.model_validate(user)


@router.post("/users/{user_id}/suspend")
def suspend(user_id: int, db: Session = Depends(get_db), admin=Depends(admin_only)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    user.is_active = False
    _audit_list(db, admin.id, "user.suspended", "user", user_id)
    db.commit()
    return {"is_active": False}


@router.post("/users/{user_id}/activate")
def activate_user(user_id: int, db: Session = Depends(get_db), admin=Depends(admin_only)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    user.is_active = True
    _audit_list(db, admin.id, "user.reactivated", "user", user_id)
    db.commit()
    return {"is_active": True}


@router.post("/users/{user_id}/revoke")
def revoke_user(user_id: int, reason: str = "", db: Session = Depends(get_db),
                admin=Depends(super_admin_only)):
    count = subs.revoke(db, user_id, admin.id, reason)
    if not count:
        raise HTTPException(status_code=404, detail="No active subscription found")
    return {"revoked": count}


@router.post("/users/{user_id}/extend")
def extend_user(user_id: int, days: int = Query(30, ge=1, le=3650), db: Session = Depends(get_db),
                admin=Depends(admin_only)):
    sub = subs.extend(db, user_id, days, admin.id)
    if sub is None:
        raise HTTPException(status_code=404, detail="No active subscription found")
    return {"expires_at": sub.expires_at.isoformat() if sub.expires_at else None}


@router.post("/grants/free", status_code=201)
def grant_free(payload: GrantIn, db: Session = Depends(get_db), admin=Depends(super_admin_only)):
    if not payload.lifetime and payload.duration_days is None:
        raise HTTPException(status_code=400, detail="Choose a duration or lifetime access")
    created = subs.grant_free(db, payload.user_ids, payload.duration_days,
                              payload.lifetime, payload.reason, admin.id)
    return {"granted": len(created)}


@router.get("/grants")
def list_grants(db: Session = Depends(get_db), admin=Depends(admin_only)):
    rows = db.query(FreeGrant).order_by(FreeGrant.created_at.desc()).limit(200).all()
    return [{
        "id": g.id, "user_id": g.user_id,
        "duration_days": g.duration_days, "lifetime": g.lifetime,
        "reason": g.reason, "granted_by": g.granted_by,
        "created_at": g.created_at.isoformat(),
    } for g in rows]


@router.get("/promo-codes", response_model=list[PromoOut])
def list_promos(db: Session = Depends(get_db), admin=Depends(admin_only)):
    return db.query(PromoCode).order_by(PromoCode.created_at.desc()).limit(200).all()


@router.post("/promo-codes", response_model=PromoOut, status_code=201)
def create_promo(payload: PromoIn, db: Session = Depends(get_db), admin=Depends(admin_only)):
    code = payload.code.upper().strip()
    if db.query(PromoCode).filter(PromoCode.code == code).first():
        raise HTTPException(status_code=409, detail="Code already exists")
    row = PromoCode(**payload.model_dump(exclude={"code"}), code=code, created_by=admin.id)
    db.add(row)
    _audit_list(db, admin.id, "promo.created", "promo", code, payload.model_dump(mode="json"))
    db.commit()
    return row


@router.post("/promo-codes/{code_id}/toggle")
def toggle_promo(code_id: int, db: Session = Depends(get_db), admin=Depends(admin_only)):
    row = db.get(PromoCode, code_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Code not found")
    row.is_active = not row.is_active
    _audit_list(db, admin.id, "promo.toggled", "promo", code_id, {"active": row.is_active})
    db.commit()
    return {"is_active": row.is_active}


@router.get("/payments", response_model=list[PaymentOut])
def list_payments(status: str = "", skip: int = 0, limit: int = Query(100, le=500),
                  db: Session = Depends(get_db), admin=Depends(support_only)):
    query = db.query(Payment)
    if status:
        query = query.filter(Payment.status == status)
    return query.order_by(Payment.created_at.desc()).offset(skip).limit(limit).all()


@router.post("/refunds")
def create_refund(payload: RefundIn, db: Session = Depends(get_db), admin=Depends(super_admin_only)):
    payment = db.get(Payment, payload.payment_id)
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    amount = float(payload.amount if payload.amount is not None else payment.amount)
    gateway = get_payment_provider()
    status = "manual-review"
    if gateway.name != "none":
        try:
            gateway.refund(str(payment.provider_payment_id or ""), amount, payload.reason)
            status = "processed"
            payment.status = PaymentStatus.refunded
        except Exception as exc:  # noqa: BLE001
            _audit_list(db, admin.id, "refund.gateway_failed", "payment", payment.id,
                        {"error": str(exc)})
    db.add(Refund(payment_id=payment.id, amount=amount, reason=payload.reason,
                  status=status, processed_by=admin.id))
    _audit_list(db, admin.id, "refund.created", "payment", payment.id,
                {"amount": amount, "status": status, "reason": payload.reason})
    db.commit()
    return {"status": status, "note": "Gateway refund recorded" if status == "processed"
            else "Gateway unavailable: recorded for manual processing; payment was not falsified."}


@router.get("/config", response_model=ConfigOut)
def get_config(db: Session = Depends(get_db), admin=Depends(admin_only)):
    cfg = subs.get_config(db)
    return ConfigOut(**cfg, payment_enabled=get_payment_provider().name != "none")


@router.patch("/config", response_model=ConfigOut)
def patch_config(payload: ConfigPatch, db: Session = Depends(get_db), admin=Depends(super_admin_only)):
    data = payload.model_dump(exclude_unset=True)
    if "auto_renewal" in data:
        raise HTTPException(status_code=403, detail="Automatic renewal is disabled by product policy")
    return subs.set_config(db, data, admin.id)


@router.get("/announcements")
def list_announcements(db: Session = Depends(get_db), admin=Depends(support_only)):
    rows = db.query(Announcement).order_by(Announcement.created_at.desc()).all()
    return [{
        "id": a.id, "title": a.title, "body": a.body,
        "is_active": a.is_active, "created_at": a.created_at.isoformat(),
    } for a in rows]


@router.post("/announcements", status_code=201)
def create_announcement(payload: AnnouncementIn, db: Session = Depends(get_db),
                        admin=Depends(admin_only)):
    row = Announcement(**payload.model_dump(), created_by=admin.id)
    db.add(row)
    _audit_list(db, admin.id, "announcement.created", "announcement", None, payload.model_dump())
    db.commit()
    return {"id": row.id}


@router.delete("/announcements/{announcement_id}", status_code=204)
def delete_announcement(announcement_id: int, db: Session = Depends(get_db),
                        admin=Depends(admin_only)):
    row = db.get(Announcement, announcement_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Announcement not found")
    db.delete(row)
    _audit_list(db, admin.id, "announcement.deleted", "announcement", announcement_id)
    db.commit()


@router.get("/audit", response_model=list[AuditOut])
def list_audit(action: str = "", skip: int = 0, limit: int = Query(100, le=500),
               db: Session = Depends(get_db), admin=Depends(admin_only)):
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action.ilike(f"%{action}%"))
    return query.order_by(AuditLog.created_at.desc()).offset(skip).limit(limit).all()


@router.post("/roles")
def change_role(payload: RoleChangeIn, db: Session = Depends(get_db),
                admin=Depends(super_admin_only)):
    user = db.get(User, payload.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.role == Role.super_admin and user.role != Role.super_admin:
        # only an existing Super Admin may promote; explicit audit record
        pass
    old = user.role
    user.role = payload.role
    _audit_list(db, admin.id, "role.changed", "user", user.id,
                {"from": old.value, "to": payload.role.value})
    db.commit()
    return {"role": user.role.value}
