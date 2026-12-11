"""Webhook-only payment confirmation and refund records. The frontend never grants paid access."""
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    Payment, PaymentStatus, PlanType, Refund, SubscriptionStatus, UsageRecord,
)
from app.schemas import PaymentOut
from app.security import get_current_user
from app.services import subscription as subs
from app.services.audit import log_audit
from app.services.payments import get_payment_provider

router = APIRouter(prefix="/payments", tags=["payments"])


@router.get("/mine", response_model=list[PaymentOut])
def my_payments(db: Session = Depends(get_db), user=Depends(get_current_user)):
    rows = (
        db.query(Payment).filter(Payment.user_id == user.id)
        .order_by(Payment.created_at.desc()).all()
    )
    return [PaymentOut.model_validate(row) for row in rows]


@router.post("/webhook/{provider}")
async def webhook(provider: str, request: Request, db: Session = Depends(get_db)):
    gateway = get_payment_provider()
    if provider != gateway.name or provider == "none":
        raise HTTPException(status_code=404, detail="Unknown payment provider")
    raw = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not gateway.verify_webhook(raw, signature):
        raise HTTPException(status_code=400, detail="Invalid webhook signature")
    try:
        event = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Malformed payload")
    event_id = str(event.get("event_id") or event.get("id") or "")
    if not event_id:
        raise HTTPException(status_code=400, detail="Missing event id")
    if db.query(Payment).filter(Payment.webhook_event_id == event_id).first():
        return {"received": True, "duplicate": True}

    entity = (
        event.get("payload", {}).get("payment", {}).get("entity", {})
        or event.get("payload", {}).get("refund", {}).get("entity", {})
    )
    order_id = entity.get("order_id")
    payment = db.query(Payment).filter(Payment.provider_order_id == order_id).first()
    if payment is None:
        raise HTTPException(status_code=400, detail="Unknown order id")

    event_name = str(event.get("event", ""))
    status = str(entity.get("status", ""))
    payment.webhook_event_id = event_id

    if "refund" in event_name:
        payment.status = PaymentStatus.refunded
        db.add(Refund(
            payment_id=payment.id,
            amount=float(entity.get("amount", payment.amount)) / 100,
            reason=event_name,
            status="processed",
        ))
        for sub in db.query(subs.Subscription).filter(
            subs.Subscription.payment_id == payment.id,
            subs.Subscription.status == SubscriptionStatus.active,
        ).all():
            sub.status = SubscriptionStatus.revoked
            sub.reason = "Payment refunded"
        log_audit(db, None, "payment.refund_webhook", "payment", payment.id, {"event": event_name})
    elif status == "captured":
        if not gateway.verify_capture(str(entity.get("id", "")), float(payment.amount)):
            raise HTTPException(status_code=400, detail="Server-side payment verification failed")
        payment.status = PaymentStatus.captured
        payment.provider_payment_id = str(entity.get("id", ""))
        cfg = subs.get_config(db)
        from app.security import active_subscription
        if active_subscription(db, payment.user_id) is None:
            subs.activate(
                db, payment.user_id, PlanType.paid,
                int(cfg["subscription_duration_days"]), "payment",
                reason="Verified payment", payment_id=payment.id,
            )
        db.add(UsageRecord(user_id=payment.user_id, action="payment.captured",
                           detail=payment.provider_order_id))
    elif status in {"failed", "authorized"}:
        payment.status = PaymentStatus.failed if status == "failed" else PaymentStatus.authorized
        payment.failure_reason = str(entity.get("error_description") or "")
    else:
        payment.failure_reason = f"Unhandled webhook event: {event_name}/{status}"

    db.commit()
    return {"received": True, "duplicate": False}
