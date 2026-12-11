"""Password hashing, JWT sessions, role-based access and subscription gating."""
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Role, Subscription, SubscriptionStatus, User

CREDENTIALS_EXCEPTION = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Authentication required",
    headers={"WWW-Authenticate": "Bearer"},
)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:72], hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(subject: int | str, extra: dict | None = None) -> str:
    payload = {
        "sub": str(subject),
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_expire_minutes),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise CREDENTIALS_EXCEPTION


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    header = request.headers.get("Authorization", "")
    if not header.lower().startswith("bearer "):
        raise CREDENTIALS_EXCEPTION
    payload = decode_access_token(header.split(" ", 1)[1].strip())
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(status_code=403, detail="Account unavailable")
    return user


def require_roles(*roles: Role):
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="Insufficient privileges")
        return user
    return dependency


super_admin_only = require_roles(Role.super_admin)
admin_only = require_roles(Role.admin, Role.super_admin)
support_only = require_roles(Role.support_admin, Role.admin, Role.super_admin)


def active_subscription(db: Session, user_id: int) -> Subscription | None:
    now = datetime.now(timezone.utc)
    return (
        db.query(Subscription)
        .filter(
            Subscription.user_id == user_id,
            Subscription.status == SubscriptionStatus.active,
            (Subscription.expires_at.is_(None)) | (Subscription.expires_at > now),
        )
        .order_by(Subscription.expires_at.desc())
        .first()
    )


def require_study_access(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
    """All roles may study, but need an active entitlement (admins can be granted one too)."""
    if active_subscription(db, user.id) is None:
        raise HTTPException(status_code=402, detail="An active subscription is required")
    return user
