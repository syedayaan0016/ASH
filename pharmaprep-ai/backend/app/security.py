"""Password and session helpers for the SQLite runtime plus production JWT auth."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from .config import settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime | None = None) -> str:
    value = value or utcnow()
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def hash_password(password: str) -> str:
    raw = password.encode("utf-8")
    try:
        import bcrypt
        return bcrypt.hashpw(raw[:72], bcrypt.gensalt(rounds=12)).decode("ascii")
    except ImportError:
        salt = secrets.token_bytes(16)
        digest = hashlib.scrypt(raw, salt=salt, n=2**14, r=8, p=1)
        return "scrypt$16384$" + base64.urlsafe_b64encode(salt + digest).decode("ascii")


def verify_password(password: str, hashed: str) -> bool:
    try:
        if hashed.startswith("scrypt$"):
            _, n_text, encoded = hashed.split("$", 2)
            data = base64.urlsafe_b64decode(encoded.encode("ascii"))
            salt, expected = data[:16], data[16:]
            actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=int(n_text), r=8, p=1)
            return hmac.compare_digest(actual, expected)
        import bcrypt
        return bcrypt.checkpw(password.encode("utf-8")[:72], hashed.encode("ascii"))
    except (ImportError, ValueError, TypeError):
        return False


def valid_email(value: str) -> bool:
    return bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]{2,}", value or ""))


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def sign(message: str, secret: str) -> str:
    """HMAC-SHA256 helper used by the isolated sandbox gateway."""
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def create_session(conn: sqlite3.Connection, user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    now = utcnow()
    conn.execute(
        "INSERT INTO sessions(token_hash,user_id,created_at,expires_at) VALUES (?,?,?,?)",
        (_token_hash(token), user_id, iso(now), iso(now + timedelta(minutes=settings.access_token_expire_minutes))),
    )
    return token


def user_from_token(token: str | None):
    if not token:
        return None
    from .db import session
    with session() as conn:
        row = conn.execute(
            """SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id
               WHERE s.token_hash=? AND s.expires_at>? AND u.is_active=1""",
            (_token_hash(token), iso()),
        ).fetchone()
    return row


def revoke_session(conn: sqlite3.Connection, token: str | None) -> None:
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))


def revoke_all_sessions(conn: sqlite3.Connection, user_id: str) -> None:
    conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))


def require_role(user, *roles: str) -> bool:
    return bool(user and user["role"] in roles)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def create_access_token(subject: int | str, extra: dict | None = None) -> str:
    now = utcnow()
    payload = {"sub": str(subject), "iat": int(now.timestamp()),
               "exp": int((now + timedelta(minutes=settings.access_token_expire_minutes)).timestamp())}
    if extra:
        payload.update(extra)
    header = _b64(b'{"alg":"HS256","typ":"JWT"}')
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    signing = f"{header}.{body}"
    signature = hmac.new(settings.secret_key.encode(), signing.encode(), hashlib.sha256).digest()
    return signing + "." + _b64(signature)


def decode_access_token(token: str) -> dict:
    try:
        header, body, signature = token.split(".")
        signing = f"{header}.{body}"
        expected = _b64(hmac.new(settings.secret_key.encode(), signing.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(expected, signature):
            raise ValueError("invalid signature")
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if int(payload["exp"]) <= int(utcnow().timestamp()):
            raise ValueError("expired token")
        return payload
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise ValueError("invalid token") from None


# Optional deployment-only FastAPI dependencies. The phone runtime remains stdlib-only.
try:
    from fastapi import Depends, HTTPException, Request, status
    from sqlalchemy.orm import Session
    from .database import get_db
    from .models import Role, Subscription, SubscriptionStatus, User
except ImportError:  # Android Python currently has no supported pydantic-core wheel.
    FASTAPI_AVAILABLE = False

    def get_current_user(*args, **kwargs):
        raise RuntimeError("FastAPI production dependencies are not installed in this runtime")

    def require_roles(*roles):
        def unavailable(*args, **kwargs):
            raise RuntimeError("FastAPI production dependencies are not installed in this runtime")
        return unavailable

    def active_subscription(*args, **kwargs):
        return None

    def require_study_access(*args, **kwargs):
        return None

    super_admin_only = admin_only = support_only = None
    CREDENTIALS_EXCEPTION = None
else:
    FASTAPI_AVAILABLE = True
    CREDENTIALS_EXCEPTION = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required",
        headers={"WWW-Authenticate": "Bearer"},
    )

    def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
        header = request.headers.get("Authorization", "")
        if not header.lower().startswith("bearer "):
            raise CREDENTIALS_EXCEPTION
        try:
            payload = decode_access_token(header.split(" ", 1)[1].strip())
            user = db.get(User, int(payload["sub"]))
        except (ValueError, TypeError):
            raise CREDENTIALS_EXCEPTION
        if user is None or not user.is_active:
            raise HTTPException(status_code=403, detail="Account unavailable")
        return user

    def require_roles(*roles):
        def dependency(user: User = Depends(get_current_user)) -> User:
            if user.role not in roles:
                raise HTTPException(status_code=403, detail="Insufficient privileges")
            return user
        return dependency

    super_admin_only = require_roles(Role.super_admin)
    admin_only = require_roles(Role.admin, Role.super_admin)
    support_only = require_roles(Role.support_admin, Role.admin, Role.super_admin)

    def active_subscription(db: Session, user_id: int):
        now = utcnow()
        return (db.query(Subscription).filter(
            Subscription.user_id == user_id,
            Subscription.status == SubscriptionStatus.active,
            (Subscription.expires_at.is_(None)) | (Subscription.expires_at > now),
        ).order_by(Subscription.expires_at.desc()).first())

    def require_study_access(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
        if active_subscription(db, user.id) is None:
            raise HTTPException(status_code=402, detail="An active subscription is required")
        return user
