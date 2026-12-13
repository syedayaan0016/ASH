"""Payment API and dedicated checkout page tests (offline)."""
import http.client
import json
import re
import threading

import pytest

from ash_ui import server
from payments import gateway, orders, razorpay
from payments.ledger import list_events


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_PAYMENTS_DB", str(tmp_path / "payments.db"))
    monkeypatch.setenv("ASH_PAYMENTS_PROVIDER", "razorpay")
    monkeypatch.setenv("ASH_PAYMENTS_CURRENCY", "INR")
    monkeypatch.setenv("ASH_PAYMENTS_AMOUNT_MINOR", "5000")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_keyid")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "prefixless_realistic_secret_2026")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "rzp_test_webhook")
    monkeypatch.delenv("ASH_PAYMENTS_LIVE", raising=False)


@pytest.fixture
def running():
    httpd = server.create_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.server_port
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


def request(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        headers = dict(headers or {})
        headers.setdefault("X-ASH-Token", server.SESSION_TOKEN)
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


def origin(port):
    return {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"}


def test_config_endpoint_exposes_no_secrets(running):
    status, _, body = request(running, "GET", "/api/payments/config")
    data = json.loads(body)
    assert status == 200
    assert data["provider"] == "razorpay"
    assert data["currency"] == "INR"
    assert "rzp_test_secret" not in body.decode()


def test_order_endpoint_creates_server_side_order(running, monkeypatch):
    def fake_checkout(amount, currency, description, success_url, cancel_url=None,
                      customer_email=None):
        return {"provider": "razorpay", "id": "order_ui_1", "order_id": "order_ui_1",
                "receipt": "ash_ui_receipt", "amount_minor": amount,
                "currency": currency, "url": "/pay/razorpay?order=order_ui_1",
                "live": False}

    monkeypatch.setattr(gateway, "create_checkout", fake_checkout)
    status, _, body = request(running, "POST", "/api/payments/order", body="{}",
                              headers=origin(running))
    assert status == 200
    data = json.loads(body)
    assert data["order_id"] == "order_ui_1"
    assert orders.get_order("order_ui_1")["status"] == "created"


def test_checkout_page_keeps_main_csp_strict(running):
    orders.create_order_record("order_page_1", "razorpay", 5000, "INR")
    status, headers, body = request(running, "GET", "/pay/razorpay?order=order_page_1")
    assert status == 200
    assert b"checkout.razorpay.com/v1/checkout.js" in body
    assert "script-src 'self' 'nonce-" in headers["Content-Security-Policy"]
    assert "unsafe-inline" not in headers["Content-Security-Policy"].split("script-src")[1].split(";")[0]
    nonce = re.search(r"nonce=\"([^\"]+)\"", body.decode()).group(1)
    assert f"'nonce-{nonce}'" in headers["Content-Security-Policy"]
    for tag in re.findall(r"<script[^>]*>", body.decode()):
        assert f'nonce="{nonce}"' in tag
    assert b"rzp_test_secret" not in body

    _, main_headers, _ = request(running, "GET", "/")
    assert main_headers["Content-Security-Policy"] == server.CONTENT_SECURITY_POLICY
    assert "checkout.razorpay.com" not in main_headers["Content-Security-Policy"]


def test_verify_endpoint_accepts_signed_callback(running, monkeypatch):
    orders.create_order_record("order_verify_1", "razorpay", 5000, "INR")
    monkeypatch.setattr(razorpay, "verify_payment_signature",
                        lambda oid, pid, sig: sig == "good")
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: {
        "id": pid, "status": "captured", "amount": 5000, "currency": "INR",
    })
    payload = json.dumps({
        "order_id": "order_verify_1",
        "razorpay_payment_id": "pay_verify_1",
        "razorpay_signature": "good",
    })
    status, _, body = request(running, "POST", "/api/payments/verify", body=payload,
                              headers=origin(running))
    assert status == 200
    assert json.loads(body)["status"] == "paid"
    assert orders.get_order("order_verify_1")["status"] == "paid"
    assert any(event["payment_id"] == "pay_verify_1" for event in list_events())


def test_verify_endpoint_rejects_bad_signature(running, monkeypatch):
    orders.create_order_record("order_bad_1", "razorpay", 5000, "INR")
    monkeypatch.setattr(razorpay, "verify_payment_signature", lambda *args: False)
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: pytest.fail("called"))
    payload = json.dumps({
        "order_id": "order_bad_1",
        "razorpay_payment_id": "pay_bad_1",
        "razorpay_signature": "bad",
    })
    status, _, body = request(running, "POST", "/api/payments/verify", body=payload,
                              headers=origin(running))
    assert status == 400
    assert "Invalid payment signature" in body.decode()
    assert orders.get_order("order_bad_1")["status"] == "created"


def test_verify_endpoint_rejects_cross_origin(running):
    status, _, _ = request(running, "POST", "/api/payments/order", body="{}", headers={
        "Content-Type": "application/json", "Origin": "http://evil.example",
    })
    assert status == 403


def test_verify_endpoint_checks_amount_from_provider(running, monkeypatch):
    orders.create_order_record("order_amount_1", "razorpay", 5000, "INR")
    monkeypatch.setattr(razorpay, "verify_payment_signature", lambda *args: True)
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: {
        "id": pid, "status": "captured", "amount": 1000, "currency": "INR",
    })
    payload = json.dumps({
        "order_id": "order_amount_1", "razorpay_payment_id": "pay_amount_1",
        "razorpay_signature": "sig",
    })
    status, _, body = request(running, "POST", "/api/payments/verify", body=payload,
                              headers=origin(running))
    assert status == 400
    assert "does not match" in body.decode()
    assert orders.get_order("order_amount_1")["status"] == "created"


def test_status_endpoint_reports_order_and_events(running):
    orders.create_order_record("order_status_1", "razorpay", 5000, "INR")
    status, _, body = request(running, "GET", "/api/payments/status?order=order_status_1")
    assert status == 200
    data = json.loads(body)
    assert data["order"]["status"] == "created"
    assert data["transitions"][0]["to_status"] == "created"
    assert data["events"] == []


def test_cancel_and_retry_endpoints(running, monkeypatch):
    orders.create_order_record("order_cancel_1", "razorpay", 5000, "INR")
    status, _, body = request(running, "POST", "/api/payments/cancel",
                              body=json.dumps({"order_id": "order_cancel_1"}),
                              headers=origin(running))
    assert status == 200
    assert json.loads(body)["status"] == "cancelled"

    def fake_checkout(amount, currency, description, success_url, **kwargs):
        return {"provider": "razorpay", "id": "order_retry_1",
                "order_id": "order_retry_1", "receipt": "ash_retry_receipt",
                "amount_minor": amount, "currency": currency,
                "url": "/pay/razorpay?order=order_retry_1", "live": False}

    monkeypatch.setattr(gateway, "create_checkout", fake_checkout)
    status, _, body = request(running, "POST", "/api/payments/retry",
                              body=json.dumps({"order_id": "order_cancel_1"}),
                              headers=origin(running))
    assert status == 200
    data = json.loads(body)
    assert data["order_id"] == "order_retry_1"
    assert orders.get_order("order_retry_1")["status"] == "created"


def test_retry_rejects_paid_order(running, monkeypatch):
    orders.create_order_record("order_paid_retry", "razorpay", 5000, "INR")
    orders.confirm_paid("order_paid_retry", "pay_done", 5000, "INR")
    monkeypatch.setattr(gateway, "create_checkout",
                        lambda *a, **k: pytest.fail("must not create a new order"))
    status, _, body = request(running, "POST", "/api/payments/retry",
                              body=json.dumps({"order_id": "order_paid_retry"}),
                              headers=origin(running))
    assert status == 400
