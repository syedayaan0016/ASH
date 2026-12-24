"""Tests for the payment gateway, webhook verification and ledger. No network."""
import hashlib
import hmac
import http.client
import json
import threading
import time

import pytest

from payments import gateway, ledger
from payments.webhook_server import create_webhook_server


@pytest.fixture(autouse=True)
def _isolated_ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("ASH_PAYMENTS_DB", str(tmp_path / "payments.db"))
    for name in ("ASH_PAYMENTS_PROVIDER", "ASH_PAYMENTS_LIVE", "STRIPE_SECRET_KEY",
                 "STRIPE_WEBHOOK_SECRET", "RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET",
                 "RAZORPAY_WEBHOOK_SECRET", "ASH_MOCK_WEBHOOK_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ASH_MOCK_WEBHOOK_SECRET", "mock-secret")


def test_mock_checkout_needs_no_keys(monkeypatch):
    monkeypatch.setenv("ASH_PAYMENTS_PROVIDER", "mock")
    session = gateway.create_checkout(
        5000, "INR", "Support ASH", "http://127.0.0.1:8765/?paid=1",
    )
    assert session["provider"] == "mock"
    assert session["id"].startswith("mock_")
    assert session["live"] is False


def test_checkout_rejects_bad_amount_and_url(monkeypatch):
    monkeypatch.setenv("ASH_PAYMENTS_PROVIDER", "mock")
    with pytest.raises(gateway.PaymentError):
        gateway.create_checkout(10, "INR", "x", "http://127.0.0.1:8765/")
    with pytest.raises(gateway.PaymentError):
        gateway.create_checkout(1000, "INR", "x", "http://example.com/")


def test_config_never_exposes_secrets(monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_supersecret")
    config = gateway.payment_config()
    assert config["stripe_key_set"] is True
    assert "sk_test_supersecret" not in json.dumps(config)


def test_stripe_key_safety(monkeypatch):
    monkeypatch.setenv("ASH_PAYMENTS_PROVIDER", "stripe")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_nope")
    with pytest.raises(gateway.PaymentError):
        gateway.create_checkout(1000, "INR", "x", "http://127.0.0.1:8765/")
    monkeypatch.setenv("ASH_PAYMENTS_LIVE", "1")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_nope")
    with pytest.raises(gateway.PaymentError):
        gateway.create_checkout(1000, "INR", "x", "https://example.com/ok")


def test_stripe_checkout_with_test_key(monkeypatch):
    monkeypatch.setenv("ASH_PAYMENTS_PROVIDER", "stripe")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_abc")

    class Response:
        status_code = 200
        content = b"{}"

        def json(self):
            return {"id": "cs_test_1", "url": "https://checkout.stripe.com/x"}

    captured = {}

    def fake_post(url, data=None, headers=None, timeout=None):
        captured.update({"url": url, "data": data, "headers": headers})
        return Response()

    monkeypatch.setattr(gateway.requests, "post", fake_post)
    session = gateway.create_checkout(1000, "INR", "Support", "http://127.0.0.1:8765/")
    assert session == {"provider": "stripe", "id": "cs_test_1",
                       "url": "https://checkout.stripe.com/x", "live": False}
    assert captured["headers"]["Authorization"] == "Bearer sk_test_abc"
    assert captured["data"]["line_items[0][price_data][unit_amount]"] == "1000"


def test_stripe_webhook_signature(monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_test")
    payload = b'{"id":"evt_1","type":"checkout.session.completed","data":{}}'
    timestamp = int(time.time())
    signed = f"{timestamp}.".encode() + payload
    signature = hmac.new(b"whsec_test", signed, hashlib.sha256).hexdigest()
    headers = {"Stripe-Signature": f"t={timestamp},v1={signature}"}

    assert gateway.verify_webhook("stripe", payload, headers) is True
    assert gateway.verify_webhook("stripe", payload + b"x", headers) is False
    assert gateway.verify_webhook(
        "stripe", payload, {"Stripe-Signature": f"t={timestamp},v1=deadbeef"},
    ) is False
    old = timestamp - 3600
    old_sig = hmac.new(b"whsec_test", f"{old}.".encode() + payload,
                      hashlib.sha256).hexdigest()
    assert gateway.verify_webhook(
        "stripe", payload, {"Stripe-Signature": f"t={old},v1={old_sig}"},
    ) is False


def test_razorpay_webhook_signature(monkeypatch):
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "rzp_whsec")
    payload = b'{"event":"payment.captured","created_at":' + str(int(time.time())).encode() + b'}'
    signature = hmac.new(b"rzp_whsec", payload, hashlib.sha256).hexdigest()
    assert gateway.verify_webhook(
        "razorpay", payload, {"X-Razorpay-Signature": signature},
    ) is True
    assert gateway.verify_webhook(
        "razorpay", payload, {"X-Razorpay-Signature": "bad"},
    ) is False


def test_webhook_without_secret_fails_closed():
    with pytest.raises(gateway.PaymentError):
        gateway.verify_webhook("stripe", b"{}", {})


def test_ledger_is_idempotent_and_totals(tmp_path):
    db = tmp_path / "ledger.db"
    assert ledger.record_event("evt_1", "stripe", "checkout.session.completed",
                               amount_minor=5000, currency="INR",
                               status="paid", path=db) is True
    assert ledger.record_event("evt_1", "stripe", "checkout.session.completed",
                               amount_minor=5000, currency="INR",
                               status="paid", path=db) is False
    assert ledger.totals(path=db) == {"paid_events": 1, "amount_minor": 5000}
    events = ledger.list_events(path=db)
    assert len(events) == 1 and events[0]["event_id"] == "evt_1"


def test_webhook_server_end_to_end():
    httpd = create_webhook_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_port

    def post(body, signature):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("POST", "/webhooks/mock", body=body, headers={
                "Content-Type": "application/json",
                "X-Mock-Signature": signature,
            })
            response = conn.getresponse()
            return response.status, response.read().decode()
        finally:
            conn.close()

    body = json.dumps({
        "event_id": "evt_mock_1", "event": "payment.captured",
        "payload": {"payment": {"entity": {
            "id": "pay_1", "amount": 2500, "currency": "INR", "status": "captured",
        }}},
    }).encode()
    good = hmac.new(b"mock-secret", body, hashlib.sha256).hexdigest()
    try:
        assert post(body, good) == (200, "ok")
        assert post(body, good) == (200, "duplicate")
        assert post(body, "bad")[0] == 400
        assert post(b"{}", good)[0] == 400
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()

    events = ledger.list_events()
    assert len(events) == 1
    assert events[0]["amount_minor"] == 2500


def test_webhook_server_refuses_non_loopback():
    with pytest.raises(ValueError):
        create_webhook_server("0.0.0.0", 0)


def test_mock_webhook_requires_configured_secret(monkeypatch):
    monkeypatch.delenv("ASH_MOCK_WEBHOOK_SECRET", raising=False)
    with pytest.raises(gateway.PaymentError):
        gateway.verify_webhook("mock", b'{"event": "payment.captured"}', {})
