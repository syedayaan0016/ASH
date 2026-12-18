"""Signed Razorpay webhook → reconciliation → ledger tests (offline)."""
import hashlib
import hmac
import http.client
import json
import threading
import time

import pytest

from payments import orders, razorpay
from payments.ledger import list_events, totals
from payments import webhook_server
from payments.webhook_server import create_webhook_server


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_PAYMENTS_DB", str(tmp_path / "payments.db"))
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_keyid")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "prefixless_realistic_secret_2026")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "rzp_test_webhook")
    monkeypatch.delenv("ASH_PAYMENTS_LIVE", raising=False)


def _payload(event_id, order_id="order_test_1", payment_id="pay_test_1",
             amount=5000, status="captured", event="payment.captured"):
    return json.dumps({
        "event": event,
        "created_at": int(time.time()),
        "event_id": event_id,
        "payload": {"payment": {"entity": {
            "id": payment_id, "order_id": order_id, "amount": amount,
            "currency": "INR", "status": status,
        }}},
    }).encode()


def _post(port, body, signature):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("POST", "/webhooks/razorpay", body=body, headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": signature,
        })
        response = conn.getresponse()
        return response.status, response.read().decode()
    finally:
        conn.close()


@pytest.fixture
def server():
    httpd = create_webhook_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.server_port
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


def _sign(body):
    return hmac.new(b"rzp_test_webhook", body, hashlib.sha256).hexdigest()


def test_signed_captured_event_credits_order_once(server, monkeypatch):
    orders.create_order_record("order_test_1", "razorpay", 5000, "INR",
                               receipt="ash_receipt_1")
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: {
        "id": pid, "order_id": "order_test_1", "status": "captured",
        "amount": 5000, "currency": "INR",
    })
    body = _payload("evt_razorpay_1")
    assert _post(server, body, _sign(body)) == (200, "ok")
    assert orders.get_order("order_test_1")["status"] == "paid"
    assert totals() == {"paid_events": 1, "amount_minor": 5000}

    # Same event id replay: no new credit.
    assert _post(server, body, _sign(body)) == (200, "duplicate")
    assert totals() == {"paid_events": 1, "amount_minor": 5000}


def test_reconciliation_records_security_event(server, monkeypatch):
    events = []
    monkeypatch.setattr(webhook_server, "_audit_payment", lambda event: events.append(event))
    orders.create_order_record("order_test_1", "razorpay", 5000, "INR")
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: {
        "id": pid, "order_id": "order_test_1", "status": "captured",
        "amount": 5000, "currency": "INR",
    })
    body = _payload("evt_audit_ok")
    assert _post(server, body, _sign(body))[0] == 200
    assert events == ["payment.webhook_reconciled"]

    # A duplicate event must not record a second reconciliation.
    assert _post(server, body, _sign(body))[0] == 200
    assert events == ["payment.webhook_reconciled"]


def test_failed_reconciliation_records_no_security_event(server, monkeypatch):
    events = []
    monkeypatch.setattr(webhook_server, "_audit_payment", lambda event: events.append(event))
    orders.create_order_record("order_test_1", "razorpay", 5000, "INR")
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: {
        "id": pid, "order_id": "order_other_1", "status": "captured",
        "amount": 5000, "currency": "INR",
    })
    body = _payload("evt_audit_wrong_order")
    assert _post(server, body, _sign(body))[0] == 400
    assert events == []


def test_invalid_signature_is_rejected(server, monkeypatch):
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: pytest.fail("called"))
    body = _payload("evt_1")
    assert _post(server, body, "deadbeef")[0] == 400
    assert list_events() == []


def test_amount_mismatch_does_not_credit(server, monkeypatch):
    orders.create_order_record("order_test_1", "razorpay", 5000, "INR")
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: {
        "id": pid, "order_id": "order_test_1", "status": "captured",
        "amount": 1000, "currency": "INR",
    })
    body = _payload("evt_mismatch", amount=1000)
    assert _post(server, body, _sign(body))[0] == 400
    assert orders.get_order("order_test_1")["status"] == "created"
    assert totals()["paid_events"] == 0


def test_payment_from_another_order_does_not_credit(server, monkeypatch):
    orders.create_order_record("order_test_1", "razorpay", 5000, "INR")
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: {
        "id": pid, "order_id": "order_other_1", "status": "captured",
        "amount": 5000, "currency": "INR",
    })
    body = _payload("evt_wrong_order")
    assert _post(server, body, _sign(body))[0] == 400
    assert orders.get_order("order_test_1")["status"] == "created"
    assert totals()["paid_events"] == 0


def test_uncaptured_payment_is_ignored(server, monkeypatch):
    orders.create_order_record("order_test_1", "razorpay", 5000, "INR")
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: {
        "id": pid, "status": "authorized", "amount": 5000, "currency": "INR",
    })
    body = _payload("evt_auth", status="authorized", event="payment.authorized")
    assert _post(server, body, _sign(body)) == (200, "ok")
    assert orders.get_order("order_test_1")["status"] == "created"


def test_different_event_same_payment_cannot_double_credit(server, monkeypatch):
    orders.create_order_record("order_test_1", "razorpay", 5000, "INR")
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: {
        "id": pid, "order_id": "order_test_1", "status": "captured",
        "amount": 5000, "currency": "INR",
    })
    first = _payload("evt_1")
    second = _payload("evt_2")  # same payment id, different event id
    assert _post(server, first, _sign(first))[0] == 200
    assert _post(server, second, _sign(second))[0] == 200  # duplicate payment
    assert totals() == {"paid_events": 1, "amount_minor": 5000}
