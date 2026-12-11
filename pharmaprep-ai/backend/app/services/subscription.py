"""Centralized subscription configuration and entitlement rules."""
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    AppConfig, FreeGrant, PlanType, PromoCode, Redemption, Subscription,
    SubscriptionStatus, UsageRecord, User,
)
from app.services.audit import log_audit

DEFAULTS = {
    "subscription_price_inr": settings.subscription_price_inr,
    "subscription_duration_days": settings.subscription_duration_days,
    "auto_renewal": settings.auto_renewal,
    "app_name": settings.app_name,
    "maintenance_mode": False,
    "registration_open": True,
    "max_upload_mb": settings.max_upload_mb,
    "upload_limit_daily": 20,
    "ai_provider": settings.ai_provider,
    "support_email": "support@pharmaprep.ai",
    "terms_url": "/terms",
    "privacy_url": "/privacy",
    "announcement": "",
}


def get_config(db: Session) -> dict:
    cfg = dict(DEFAULTS)
    for row in db.query(AppConfig).all():
        try:
            cfg[row.key] = json.loads(row.value)
        except (TypeError, ValueError):
            continue
    return cfg


def set_config(db: Session, values: dict, admin_id: int) -> dict:
    for key, value in values.items():
        if value is None:
            continue
        row = db.get(AppConfig, key)
        if row is None:
            row = AppConfig(key=key, value="")
            db.add(row)
        row.value = json.dumps(value)
        row.updated_by = admin_id
    log_audit(db, admin_id, "config_change", target_type="config", details=values)
    db.commit()
    return get_config(db)


def expire_stale(db: Session) -> int:
    now = datetime.now(timezone.utc)
    stale = (
        db.query(Subscription)
        .filter(
            Subscription.status == SubscriptionStatus.active,
            Subscription.expires_at.isnot(None),
            Subscription.expires_at <= now,
        )
        .all()
    )
    for sub in stale:
        sub.status = SubscriptionStatus.expired
    if stale:
        db.commit()
    return len(stale)


def activate(
    db: Session,
    user_id: int,
    plan_type: PlanType,
    days: int | None,
    source: str,
    reason: str = "",
    granted_by: int | None = None,
    payment_id: int | None = None,
) -> Subscription:
    now = datetime.now(timezone.utc)
    sub = Subscription(
        user_id=user_id,
        plan_type=plan_type,
        status=SubscriptionStatus.active,
        starts_at=now,
        expires_at=None if days is None else now + timedelta(days=days),
        source=source,
        reason=reason,
        granted_by=granted_by,
        payment_id=payment_id,
    )
    db.add(sub)
    db.flush()
    db.add(UsageRecord(user_id=user_id, action="subscription.activated",
                       detail=f"{plan_type.value}/{source}"))
    db.flush()
    return sub


def grant_free(
    db: Session, user_ids: list[int], days: int | None, lifetime: bool, reason: str, admin_id: int
) -> list[Subscription]:
    created = []
    for uid in user_ids:
        if db.get(User, uid) is None:
            continue
        sub = activate(
            db, uid,
            PlanType.lifetime if lifetime else PlanType.free,
            None if lifetime else days,
            "grant", reason, admin_id,
        )
        db.add(FreeGrant(user_id=uid, duration_days=None if lifetime else days,
                         lifetime=lifetime, reason=reason, granted_by=admin_id))
        log_audit(db, admin_id, "subscription_grant", "user", uid,
                  {"days": days, "lifetime": lifetime, "reason": reason})
        created.append(sub)
    db.commit()
    return created


def extend(db: Session, user_id: int, days: int, admin_id: int) -> Subscription | None:
    sub = (
        db.query(Subscription)
        .filter(Subscription.user_id == user_id, Subscription.status == SubscriptionStatus.active)
        .order_by(Subscription.expires_at.desc())
        .first()
    )
    if sub is None:
        return None
    if sub.expires_at is not None:
        sub.expires_at = sub.expires_at + timedelta(days=days)
    log_audit(db, admin_id, "subscription_extend", "subscription", sub.id, {"days": days})
    db.commit()
    return sub


def revoke(db: Session, user_id: int, admin_id: int, reason: str = "") -> int:
    subs = (
        db.query(Subscription)
        .filter(Subscription.user_id == user_id, Subscription.status == SubscriptionStatus.active)
        .all()
    )
    for sub in subs:
        sub.status = SubscriptionStatus.revoked
        sub.reason = reason
    log_audit(db, admin_id, "subscription_revoke", "user", user_id, {"reason": reason})
    db.commit()
    return len(subs)


def redeem(db: Session, user_id: int, code_text: str) -> Subscription:
    now = datetime.now(timezone.utc)
    code = db.query(PromoCode).filter(PromoCode.code == code_text.upper()).first()
    if code is None or not code.is_active:
        raise ValueError("Invalid code")
    if code.expires_at and code.expires_at < now:
        raise ValueError("Code expired")
    if code.uses >= code.max_uses:
        raise ValueError("Code exhausted")
    if db.query(Redemption).filter_by(code_id=code.id, user_id=user_id).first():
        raise ValueError("Already redeemed by this account")
    code.uses += 1
    db.add(Redemption(code_id=code.id, user_id=user_id))
    db.flush()
    return activate(db, user_id, PlanType.free, code.duration_days, "code",
                    reason=f"Promo {code.code}")
