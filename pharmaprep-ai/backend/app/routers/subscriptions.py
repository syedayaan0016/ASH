"""Public pricing configuration, student entitlement, redemption and checkout creation."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Payment, PaymentStatus, PlanType, UsageRecord
from app.schemas import AccessOut, CheckoutOut, ConfigOut, RedeemIn, SubscriptionOut
from app.security import active_subscription, get_current_user
from app.services import subscription as subs
from app.services.payments import GatewayUnavailable, get_payment_provider

router = APIRouter(prefix="/subscriptions", tags=["subscriptions"])


@router.get("/config", response_model=ConfigOut)
def public_config(db: Session = Depends(get_db)):
    cfg = subs.get_config(db)
    return ConfigOut(**cfg, payment_enabled=get_payment_provider().name != "none")


@router.get("/access", response_model=AccessOut)
def my_access(db: Session = Depends(get_db), user=Depends(get_current_user)):
    subs.expire_stale(db)
    cfg = subs.get_config(db)
    current = active_subscription(db, user.id)
    return AccessOut(
        has_access=current is not None,
        subscription=SubscriptionOut.model_validate(current) if current else None,
        price_inr=int(cfg["subscription_price_inr"]),
        duration_days=int(cfg["subscription_duration_days"]),
        auto_renewal=bool(cfg["auto_renewal"]),
    )


@router.get("/mine", response_model=list[SubscriptionOut])
def my_subscriptions(db: Session = Depends(get_db), user=Depends(get_current_user)):
    subs.expire_stale(db)
    rows = (
        db.query(subs.Subscription)
        .filter(subs.Subscription.user_id == user.id)
        .order_by(subs.Subscription.created_at.desc())
        .all()
    )
    return [SubscriptionOut.model_validate(row) for row in rows]


@router.post("/redeem", response_model=SubscriptionOut)
def redeem(payload: RedeemIn, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        new_sub = subs.redeem(db, user.id, payload.code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return SubscriptionOut.model_validate(new_sub)


@router.post("/checkout", response_model=CheckoutOut)
def checkout(db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Creates a gateway order only. Entitlement is granted exclusively by a verified webhook."""
    cfg = subs.get_config(db)
    if not cfg.get("registration_open", True):
        pass  # registration gate does not affect checkout
    provider = get_payment_provider()
    amount = float(cfg["subscription_price_inr"])
    receipt = f"pp_{user.id}_{uuid.uuid4().hex[:10]}"
    order_id = receipt
    checkout_url = None
    note = ""
    if provider.name != "none":
        try:
            order = provider.create_order(amount, "INR", receipt)
            order_id = str(order["id"])
            checkout_url = order.get("checkout_url")
        except Exception as exc:  # noqa: BLE001 - surface the real gateway error
            raise HTTPException(status_code=502, detail=f"Payment gateway error: {exc}")
    else:
        note = "Payment gateway is not configured. No order was created and no access will be granted."
    payment = Payment(
        user_id=user.id,
        provider=provider.name,
        provider_order_id=order_id,
        amount=amount,
        currency="INR",
        status=PaymentStatus.created,
        failure_reason=note,
    )
    db.add(payment)
    db.add(UsageRecord(user_id=user.id, action="checkout.started", detail=order_id))
    db.commit()
    if provider.name == "none":
        raise HTTPException(status_code=503, detail=note)
    return CheckoutOut(order_id=order_id, amount=amount, currency="INR",
                       provider=provider.name, checkout_url=checkout_url, note=note)
