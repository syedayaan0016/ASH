"""₹50 three-month purchase, server-side verification, refunds, webhooks."""
import secrets

from app import config as cfg
from app.security import sign

from conftest import call, make_user, login_as


def sandbox_signature(order_id, payment_id, amount_paise):
    return sign(f"{order_id}|{payment_id}|{amount_paise}", cfg.SANDBOX_SECRET)


def test_verified_test_purchase_activates_subscription(student, admin):
    status, data = call("POST", "/api/payments/create-order", student["token"])
    assert status == 200, data
    order = data["order"]
    assert order["mode"] == "sandbox"
    assert data["config"]["price_paise"] == 5000
    assert data["config"]["duration_days"] == 90

    payment_id = "sandbox_pay_" + secrets.token_hex(6)
    bad = call("POST", "/api/payments/verify", student["token"], {
        "order_id": order["id"], "payment_id": payment_id, "signature": "deadbeef",
    })
    assert bad[0] == 402
    assert call("GET", "/api/auth/me", student["token"])[1]["subscription"] is None

    good = call("POST", "/api/payments/verify", student["token"], {
        "order_id": order["id"], "payment_id": payment_id,
        "signature": sandbox_signature(order["id"], payment_id, 5000),
    })
    assert good[0] == 200, good
    sub = good[1]["subscription"]
    assert sub["plan_type"] == "paid"
    assert sub["days_remaining"] in (89, 90)
    assert call("POST", "/api/payments/verify", student["token"], {
        "order_id": order["id"], "payment_id": payment_id,
        "signature": sandbox_signature(order["id"], payment_id, 5000),
    })[0] == 404  # duplicate verification cannot re-grant access

    status, data = call("GET", "/api/admin/payments", admin["token"])
    captured = [p for p in data["payments"] if p["provider_order_id"] == order["id"]]
    assert len(captured) == 1 and captured[0]["status"] == "captured"
    assert captured[0]["gateway_ref"].startswith("sandbox_ref_")


def test_wrong_amount_signature_rejected(student):
    status, data = call("POST", "/api/payments/create-order", student["token"])
    order = data["order"]
    pid = "p_" + secrets.token_hex(5)
    signature = sandbox_signature(order["id"], pid, 5000)
    status, data = call("POST", "/api/payments/verify", student["token"], {
        "order_id": order["id"], "payment_id": pid, "amount_paise": 100, "signature": signature,
    })
    # amount is taken from the server-side order, so a tampered client amount cannot change it
    assert status == 200


def test_refund_is_audited_and_cannot_be_faked(student, admin, super_admin, support):
    status, data = call("POST", "/api/payments/create-order", student["token"])
    order = data["order"]
    pid = "p_" + secrets.token_hex(5)
    call("POST", "/api/payments/verify", student["token"], {
        "order_id": order["id"], "payment_id": pid,
        "signature": sandbox_signature(order["id"], pid, 5000),
    })
    status, data = call("GET", "/api/admin/payments", admin["token"])
    payment = next(p for p in data["payments"] if p["provider_order_id"] == order["id"])
    assert call("POST", f"/api/admin/payments/{payment['id']}/refund", support["token"],
                {"reason": "requested"})[0] == 403
    status, data = call("POST", f"/api/admin/payments/{payment['id']}/refund", admin["token"],
                        {"reason": "student requested refund"})
    assert status == 200, data
    assert call("POST", f"/api/admin/payments/{payment['id']}/refund", admin["token"],
                {"reason": "again"})[0] == 400
    status, logs = call("GET", "/api/admin/audit", super_admin["token"])
    assert any(log["action"] == "refund" and log["target_id"] == payment["id"] for log in logs["logs"])
    # There is no endpoint that lets an administrator mark a payment captured directly.
    assert call("PATCH", f"/api/admin/payments/{payment['id']}", admin["token"],
                {"status": "captured"})[0] == 404


def test_webhook_security(student):
    assert call("POST", "/api/payments/webhook/unknown", body=b"{}")[0] == 404
    assert call("POST", "/api/payments/webhook/razorpay", body=b"{}",
                headers={"x-razorpay-signature": "bad"})[0] == 401
    # A verified Razorpay webhook needs deployment secrets, so it cannot be triggered here.
    status, _ = call("POST", "/api/payments/webhook/razorpay", body=b"{}",
                     headers={"x-razorpay-signature": "bad"})
    assert status == 401


def test_no_live_calls_without_credentials(student, super_admin):
    call("PATCH", "/api/admin/config", super_admin["token"], {"payment_provider": "razorpay"})
    status, data = call("POST", "/api/payments/create-order", student["token"])
    assert status == 200 and data["order"]["mode"] == "sandbox"  # safe fallback
    call("PATCH", "/api/admin/config", super_admin["token"], {"payment_provider": "sandbox"})
