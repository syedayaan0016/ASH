"""Centralized pricing, grants, extensions, revocations and promo codes."""
import secrets

from app.db import connect, transaction
from app.security import parse_iso, utcnow
from app.services import subscriptions

from conftest import call, make_user

DURATION_CASES = [(7, 7), (30, 30), (90, 90), (180, 180), (365, 365), (45, 45)]


def test_central_pricing_config(student, admin, super_admin):
    status, data = call("GET", "/api/config/public")
    assert status == 200 and data["price_paise"] == 5000
    assert call("PATCH", "/api/admin/config", student["token"], {"price_paise": 100})[0] == 403
    status, data = call("PATCH", "/api/admin/config", super_admin["token"], {"price_paise": 7500})
    assert status == 200 and data["config"]["price_paise"] == 7500
    assert call("GET", "/api/config/public")[1]["price_paise"] == 7500
    status, logs = call("GET", "/api/admin/audit", super_admin["token"])
    assert any(log["action"] == "config_change" and log["target_id"] == "price_paise"
               for log in logs["logs"])
    call("PATCH", "/api/admin/config", super_admin["token"], {"price_paise": 5000})


def test_free_grant_durations(admin):
    for days, expected in DURATION_CASES:
        uid = make_user(f"grant{days}_{secrets.token_hex(3)}@example.com")
        status, data = call("POST", f"/api/admin/users/{uid}/grant", admin["token"],
                            {"days": days, "reason": "test grant"})
        assert status == 200, data
        delta = (parse_iso(data["subscription"]["expires_at"]) - utcnow()).days
        assert expected - 1 <= delta <= expected, (days, delta)


def test_lifetime_grant_and_extension(admin):
    uid = make_user(f"life_{secrets.token_hex(4)}@example.com")
    status, data = call("POST", f"/api/admin/users/{uid}/grant", admin["token"],
                        {"days": None, "reason": "lifetime grant"})
    assert status == 200 and data["subscription"]["lifetime"] is True

    uid2 = make_user(f"ext_{secrets.token_hex(4)}@example.com")
    call("POST", f"/api/admin/users/{uid2}/grant", admin["token"], {"days": 30, "reason": "initial"})
    first = call("GET", "/api/admin/users/" + uid2, admin["token"])[1]
    status, data = call("POST", f"/api/admin/users/{uid2}/extend", admin["token"], {"days": 15})
    assert status == 200, data
    second = call("GET", "/api/admin/users/" + uid2, admin["token"])[1]
    first_exp = first["subscriptions"][0]["expires_at"]
    second_exp = next(s["expires_at"] for s in second["subscriptions"] if s["expires_at"])
    assert parse_iso(second_exp) > parse_iso(first_exp)


def test_revoke_records_audit(super_admin):
    uid = make_user(f"revoke_{secrets.token_hex(4)}@example.com")
    call("POST", f"/api/admin/users/{uid}/grant", super_admin["token"],
         {"days": 90, "reason": "granted"})
    with transaction() as conn:
        actor = conn.execute("SELECT * FROM users WHERE id=?", (super_admin["id"],)).fetchone()
        subscriptions.revoke(conn, uid, "policy violation", actor)
    status, logs = call("GET", "/api/admin/audit", super_admin["token"])
    assert any(log["action"] == "subscription_revoke" for log in logs["logs"])


def test_promo_code_redemption(student, other_student, admin):
    code = "PROMO" + secrets.token_hex(3).upper()
    status, _ = call("POST", "/api/admin/codes", admin["token"],
                     {"code": code, "duration_days": 30, "max_uses": 1, "note": "launch offer"})
    assert status == 201
    status, data = call("POST", "/api/subscription/redeem", student["token"], {"code": code.lower()})
    assert status == 200 and data["subscription"]["days_remaining"] in (29, 30)
    assert call("POST", "/api/subscription/redeem", student["token"], {"code": code})[0] == 404
    assert call("POST", "/api/subscription/redeem", other_student["token"], {"code": code})[0] == 404
    assert call("POST", "/api/subscription/redeem", student["token"], {"code": "DOESNOTEXIST"})[0] == 404


def test_bulk_grants_and_expiry(student, admin):
    uid2 = make_user(f"bulk_{secrets.token_hex(4)}@example.com")
    status, data = call("POST", "/api/admin/grants/bulk", admin["token"],
                        {"user_ids": [student["id"], uid2], "days": 7, "reason": "campaign"})
    assert status == 200 and data["granted"] == 2
    conn = connect()
    conn.execute("UPDATE subscriptions SET expires_at=? WHERE user_id=? AND active=1",
                 ("2000-01-01T00:00:00Z", student["id"]))
    conn.commit()
    conn.close()
    status, data = call("GET", "/api/auth/me", student["token"])
    assert status == 200 and data["subscription"] is None
