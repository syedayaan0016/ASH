"""Payment API and dedicated checkout page tests (offline)."""
import hashlib
import hmac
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


def session_token(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/")
        response = conn.getresponse()
        body = response.read().decode("utf-8")
        match = re.search(r'<meta name="ash-token" content="([^"]+)"', body)
        assert response.status == 200 and match
        return match.group(1)
    finally:
        conn.close()


def request(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        headers = dict(headers or {})
        headers.setdefault("X-ASH-Token", session_token(port))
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


def test_checkout_page_requires_session_token(running):
    orders.create_order_record("order_page_tok", "razorpay", 5000, "INR")
    conn = http.client.HTTPConnection("127.0.0.1", running, timeout=5)
    conn.request("GET", "/pay/razorpay?order=order_page_tok")
    response = conn.getresponse()
    body = response.read()
    conn.close()
    assert response.status == 401
    assert b"Missing or invalid session token" in body


def test_non_ascii_session_token_is_rejected_not_crash(running):
    conn = http.client.HTTPConnection("127.0.0.1", running, timeout=5)
    conn.request("GET", "/api/status", headers={"X-ASH-Token": "é"})
    response = conn.getresponse()
    body = response.read()
    conn.close()
    assert response.status == 401
    assert b"Missing or invalid session token" in body


def test_checkout_page_accepts_token_query_param(running):
    orders.create_order_record("order_page_tokq", "razorpay", 5000, "INR")
    token = session_token(running)
    conn = http.client.HTTPConnection("127.0.0.1", running, timeout=5)
    conn.request("GET", f"/pay/razorpay?order=order_page_tokq&token={token}")
    response = conn.getresponse()
    body = response.read()
    conn.close()
    assert response.status == 200
    assert b"ASH Pay" in body


def pay_capability(port, order_id):
    token = session_token(port)
    return hmac.new(token.encode(), f"pay:{order_id}".encode(),
                    hashlib.sha256).hexdigest()


def test_checkout_page_accepts_order_capability_and_hides_session_token(running):
    orders.create_order_record("order_page_cap", "razorpay", 5000, "INR")
    token = session_token(running)
    conn = http.client.HTTPConnection("127.0.0.1", running, timeout=5)
    capability = pay_capability(running, "order_page_cap")
    conn.request("GET", f"/pay/razorpay?order=order_page_cap&token={capability}")
    response = conn.getresponse()
    body = response.read()
    conn.close()
    assert response.status == 200
    assert b"ASH Pay" in body
    # The full session token must never be embedded in the checkout page.
    assert token.encode() not in body
    assert capability.encode() in body


def test_order_response_url_carries_capability_not_session_token(running, monkeypatch):
    def fake_checkout(amount, currency, description, success_url, cancel_url=None,
                      customer_email=None):
        return {"provider": "razorpay", "id": "order_cap_url", "order_id": "order_cap_url",
                "receipt": "ash_cap_receipt", "amount_minor": amount,
                "currency": currency, "url": "/pay/razorpay?order=order_cap_url",
                "live": False}

    monkeypatch.setattr(gateway, "create_checkout", fake_checkout)
    status, _, body = request(running, "POST", "/api/payments/order", body="{}",
                              headers=origin(running))
    assert status == 200
    url = json.loads(body)["url"]
    assert "token=" in url
    assert session_token(running) not in url
    assert pay_capability(running, "order_cap_url") in url


def test_verify_accepts_order_capability_rejects_other_order(running, monkeypatch):
    orders.create_order_record("order_cap_verify", "razorpay", 5000, "INR")
    orders.create_order_record("order_cap_other", "razorpay", 5000, "INR")
    monkeypatch.setattr(razorpay, "verify_payment_signature",
                        lambda oid, pid, sig: sig == "good")
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: {
        "id": pid, "order_id": "order_cap_verify", "status": "captured",
        "amount": 5000, "currency": "INR",
    })
    payload = json.dumps({
        "order_id": "order_cap_verify",
        "razorpay_payment_id": "pay_cap_1",
        "razorpay_signature": "good",
    })
    capability = pay_capability(running, "order_cap_verify")
    status, _, body = request(
        running, "POST", "/api/payments/verify", body=payload,
        headers={"Content-Type": "application/json",
                 "Origin": f"http://127.0.0.1:{running}",
                 "X-ASH-Token": capability})
    assert status == 200
    assert json.loads(body)["status"] == "paid"

    payload2 = json.dumps({
        "order_id": "order_cap_other",
        "razorpay_payment_id": "pay_cap_2",
        "razorpay_signature": "good",
    })
    status, _, body = request(
        running, "POST", "/api/payments/verify", body=payload2,
        headers={"Content-Type": "application/json",
                 "Origin": f"http://127.0.0.1:{running}",
                 "X-ASH-Token": pay_capability(running, "order_cap_verify")})
    # Capability for a different order must not authorize this order.
    assert status == 401
    assert orders.get_order("order_cap_other")["status"] == "created"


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
        "id": pid, "order_id": "order_verify_1", "status": "captured",
        "amount": 5000, "currency": "INR",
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
        "id": pid, "order_id": "order_amount_1", "status": "captured",
        "amount": 1000, "currency": "INR",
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


def test_verify_endpoint_rejects_payment_bound_to_another_order(running, monkeypatch):
    orders.create_order_record("order_expected_1", "razorpay", 5000, "INR")
    monkeypatch.setattr(razorpay, "verify_payment_signature", lambda *args: True)
    monkeypatch.setattr(razorpay, "fetch_payment", lambda pid: {
        "id": pid, "order_id": "order_other_1", "status": "captured",
        "amount": 5000, "currency": "INR",
    })
    payload = json.dumps({
        "order_id": "order_expected_1", "razorpay_payment_id": "pay_other_1",
        "razorpay_signature": "sig",
    })
    status, _, body = request(running, "POST", "/api/payments/verify", body=payload,
                              headers=origin(running))
    assert status == 400
    assert "does not match" in body.decode()
    assert orders.get_order("order_expected_1")["status"] == "created"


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
