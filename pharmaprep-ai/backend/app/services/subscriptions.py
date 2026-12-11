"""Centralized subscription policy. Price/duration are NEVER hardcoded in UI."""
from __future__ import annotations

import secrets
import sqlite3
from datetime import timedelta

from ..db import config_map, transaction
from ..security import iso, parse_iso, utcnow
from . import audit

LIFETIME_DAYS = 0  # sentinel: expires_at NULL


def public_config(conn: sqlite3.Connection | None = None) -> dict:
    cfg = config_map(conn)
    return {
        "product_name": cfg["product_name"],
        "price_paise": int(cfg["price_paise"]),
        "currency": cfg["currency"],
        "duration_days": int(cfg["duration_days"]),
        "paid_enabled": cfg["paid_enabled"].lower() == "true",
        "registration_enabled": cfg["registration_enabled"].lower() == "true",
        "maintenance_mode": cfg["maintenance_mode"].lower() == "true",
        "payment_provider": cfg["payment_provider"],
        "upload_limit_mb": int(cfg["upload_limit_mb"]),
        "daily_processing_limit": int(cfg["daily_processing_limit"]),
        "support_email": cfg["support_email"],
        "terms_url": cfg["terms_url"],
        "privacy_url": cfg["privacy_url"],
        "brand_accent": cfg["brand_accent"],
    }


def set_config(key: str, value, actor: sqlite3.Row) -> dict:
    with transaction() as conn:
        allowed = set(config_map(conn).keys())
        if key not in allowed:
            raise ValueError("unknown configuration key")
        conn.execute("UPDATE app_config SET value=? WHERE key=?", (str(value), key))
        audit.log(conn, actor, "config_change", "config", key, f"value={value}")
        return public_config(conn)


def expire_stale(conn: sqlite3.Connection) -> None:
    conn.execute(
        "UPDATE subscriptions SET active=0 WHERE active=1 AND expires_at IS NOT NULL AND expires_at<=?",
        (iso(),),
    )


def effective(conn: sqlite3.Connection, user_id: str) -> dict | None:
    expire_stale(conn)
    row = conn.execute(
        """SELECT * FROM subscriptions WHERE user_id=? AND active=1
           AND (expires_at IS NULL OR expires_at>?) ORDER BY created_at DESC LIMIT 1""",
        (user_id, iso()),
    ).fetchone()
    if not row:
        return None
    expires = parse_iso(row["expires_at"])
    return {
        "id": row["id"],
        "plan_type": row["plan_type"],
        "source": row["source"],
        "reason": row["reason"],
        "starts_at": row["starts_at"],
        "expires_at": row["expires_at"],
        "lifetime": expires is None,
        "days_remaining": None if expires is None else max(0, (expires - utcnow()).days),
        "expiring_soon": bool(expires and 0 <= (expires - utcnow()).days <= 7),
    }


def grant(
    conn: sqlite3.Connection,
    user_id: str,
    days: int | None,
    reason: str,
    actor: sqlite3.Row | dict,
    plan_type: str = "free",
    source: str = "",
) -> dict:
    if days is not None and (not isinstance(days, int) or days < 1 or days > 36500):
        raise ValueError("days must be between 1 and 36500, or null for lifetime")
    sub_id = "sub_" + secrets.token_hex(10)
    expires = None if days is None else iso(utcnow() + timedelta(days=days))
    conn.execute(
        """INSERT INTO subscriptions(id,user_id,plan_type,source,granted_by,reason,
                                      starts_at,expires_at,active,created_at)
           VALUES (?,?,?,?,?,?,?,?,1,?)""",
        (
            sub_id,
            user_id,
            plan_type,
            source or f"grant:{actor['id']}",
            actor["id"],
            reason,
            iso(),
            expires,
            iso(),
        ),
    )
    if plan_type == "free":
        conn.execute(
            """INSERT INTO free_grants(id,user_id,granted_by,days,reason,created_at)
               VALUES (?,?,?,?,?,?)""",
            ("fg_" + secrets.token_hex(9), user_id, actor["id"], days, reason, iso()),
        )
    audit.log(
        conn,
        actor,
        "subscription_grant",
        "subscription",
        sub_id,
        f"user={user_id} days={days or 'lifetime'} reason={reason[:120]}",
    )
    return effective(conn, user_id)


def extend(conn: sqlite3.Connection, user_id: str, days: int, actor: sqlite3.Row) -> dict:
    if not isinstance(days, int) or days < 1 or days > 36500:
        raise ValueError("invalid extension duration")
    expire_stale(conn)
    row = conn.execute(
        """SELECT * FROM subscriptions WHERE user_id=? AND active=1
           AND (expires_at IS NULL OR expires_at>?) ORDER BY created_at DESC LIMIT 1""",
        (user_id, iso()),
    ).fetchone()
    if not row:
        return grant(conn, user_id, days, "extension of expired access", actor)
    if row["expires_at"] is None:
        return effective(conn, user_id)
    new_expiry = iso(parse_iso(row["expires_at"]) + timedelta(days=days))
    conn.execute("UPDATE subscriptions SET expires_at=? WHERE id=?", (new_expiry, row["id"]))
    audit.log(
        conn, actor, "subscription_extension", "subscription", row["id"],
        f"user={user_id} +{days} days -> {new_expiry}",
    )
    return effective(conn, user_id)


def revoke(conn: sqlite3.Connection, user_id: str, reason: str, actor: sqlite3.Row) -> None:
    expire_stale(conn)
    row = conn.execute(
        "SELECT * FROM subscriptions WHERE user_id=? AND active=1 ORDER BY created_at DESC LIMIT 1",
        (user_id,),
    ).fetchone()
    if not row:
        return
    conn.execute("UPDATE subscriptions SET active=0 WHERE id=?", (row["id"],))
    audit.log(
        conn, actor, "subscription_revoke", "subscription", row["id"],
        f"user={user_id} reason={reason[:120]}",
    )


def create_code(conn: sqlite3.Connection, code: str, days: int, max_uses: int,
                expires_at: str | None, actor: sqlite3.Row, note: str = "") -> dict:
    code = code.strip().upper()
    if not code.isalnum() or not (4 <= len(code) <= 24):
        raise ValueError("code must be 4-24 alphanumeric characters")
    if days < 1 or max_uses < 1:
        raise ValueError("invalid duration or usage limit")
    conn.execute(
        """INSERT INTO promo_codes(code,duration_days,max_uses,uses,expires_at,
                                   active,created_by,created_at,note)
           VALUES (?,?,?,0,?,1,?,?,?)""",
        (code, days, max_uses, expires_at, actor["id"], iso(), note),
    )
    audit.log(conn, actor, "promo_code_create", "promo_code", code, f"days={days} max_uses={max_uses}")
    return {"code": code, "duration_days": days, "max_uses": max_uses}


def redeem(conn: sqlite3.Connection, user_id: str, code: str) -> dict:
    code = code.strip().upper()
    row = conn.execute("SELECT * FROM promo_codes WHERE code=?", (code,)).fetchone()
    if not row or not row["active"]:
        raise LookupError("invalid code")
    if row["expires_at"] and parse_iso(row["expires_at"]) < utcnow():
        raise LookupError("code has expired")
    if row["uses"] >= row["max_uses"]:
        raise LookupError("code has reached its usage limit")
    if conn.execute(
        "SELECT 1 FROM redemptions WHERE code=? AND user_id=?", (code, user_id)
    ).fetchone():
        raise LookupError("you have already redeemed this code")
    result = grant(conn, user_id, row["duration_days"], f"promo code {code}",
                   {"id": "system", "role": "system"}, "promo", f"code:{code}")
    conn.execute("UPDATE promo_codes SET uses=uses+1 WHERE code=?", (code,))
    conn.execute(
        """INSERT INTO redemptions(id,code,user_id,subscription_id,created_at)
           VALUES (?,?,?,?,?)""",
        ("red_" + secrets.token_hex(8), code, user_id, result["id"], iso()),
    )
    return result
