"""Offline Razorpay adapter tests. TEST MODE only; no network calls."""
import hashlib
import hmac

import pytest

from payments import gateway, razorpay


@pytest.fixture(autouse=True)
def _test_keys(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_PAYMENTS_DB", str(tmp_path / "payments.db"))
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_keyid")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "prefixless_realistic_secret_2026")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "rzp_test_webhook")
    monkeypatch.delenv("ASH_PAYMENTS_LIVE", raising=False)
    monkeypatch.delenv("ASH_PAYMENTS_CURRENCIES", raising=False)


class Response:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self.content = b"{}" if data is not None else b""
        self._data = data

    def json(self):
        return self._data


def test_create_order_payload_and_safe_response(monkeypatch):
    captured = {}

    def fake_request(method, url, **kwargs):
        captured.update(method=method, url=url, auth=kwargs.get("auth"),
                        payload=kwargs.get("json"))
        return Response(data={
            "id": "order_test_1", "amount": 5000, "currency": "INR",
            "receipt": "ash_test_1", "status": "created",
        })

    monkeypatch.setattr(razorpay.requests, "request", fake_request)
    result = razorpay.create_order(5000, "INR", "Support ASH", receipt="ash_test_1")
    assert captured["method"] == "POST"
    assert captured["url"] == razorpay.ORDERS_API
    assert captured["auth"] == ("rzp_test_keyid", "prefixless_realistic_secret_2026")
    assert captured["payload"]["amount"] == 5000
    assert captured["payload"]["currency"] == "INR"
    assert captured["payload"]["receipt"] == "ash_test_1"
    assert result["key_id"] == "rzp_test_keyid"
    assert "prefixless_realistic_secret_2026" not in str(result)
    assert result["live"] is False


def test_create_order_validates_amount_currency_and_receipt(monkeypatch):
    with pytest.raises(gateway.PaymentError):
        razorpay.create_order(10, "INR")
    with pytest.raises(gateway.PaymentError):
        razorpay.create_order(1000, "USD")
    with pytest.raises(gateway.PaymentError):
        razorpay.create_order(1000, "INR", receipt="../../bad")
    monkeypatch.setenv("ASH_PAYMENTS_CURRENCIES", "INR,USD")
    assert "USD" in razorpay.allowed_currencies()


def test_create_order_rejects_live_key_without_opt_in(monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_keyid")

    def no_network(*args, **kwargs):
        pytest.fail("unexpected network call during key gate test")

    monkeypatch.setattr(razorpay.requests, "request", no_network)
    with pytest.raises(gateway.PaymentError):
        razorpay.create_order(1000, "INR")


def test_test_key_with_prefixless_secret_works_in_test_mode():
    assert razorpay.credentials() == (
        "rzp_test_keyid", "prefixless_realistic_secret_2026",
    )


def test_live_key_requires_explicit_live_mode_opt_in(monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_examplekeyid")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "prefixless_live_secret_example")
    with pytest.raises(gateway.PaymentError) as error:
        razorpay.credentials()
    assert "prefixless_live_secret_example" not in str(error.value)
    monkeypatch.setenv("ASH_PAYMENTS_LIVE", "1")
    assert razorpay.credentials() == (
        "rzp_live_examplekeyid", "prefixless_live_secret_example",
    )


def test_live_mode_rejects_test_key(monkeypatch):
    monkeypatch.setenv("ASH_PAYMENTS_LIVE", "1")
    with pytest.raises(gateway.PaymentError):
        razorpay.credentials()


def test_unprefixed_key_id_is_rejected_in_all_modes(monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "keyid_without_mode_prefix")
    with pytest.raises(gateway.PaymentError):
        razorpay.credentials()
    monkeypatch.setenv("ASH_PAYMENTS_LIVE", "1")
    with pytest.raises(gateway.PaymentError):
        razorpay.credentials()


def test_create_order_rejects_api_error(monkeypatch):
    def fake_request(method, url, **kwargs):
        return Response(status=400, data={"error": {"description": "bad amount"}})

    monkeypatch.setattr(razorpay.requests, "request", fake_request)
    with pytest.raises(gateway.PaymentError, match="bad amount"):
        razorpay.create_order(1000, "INR")


def test_payment_signature_verification():
    order_id, payment_id = "order_test_1", "pay_test_1"
    signature = hmac.new(
        b"prefixless_realistic_secret_2026", f"{order_id}|{payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    assert razorpay.verify_payment_signature(order_id, payment_id, signature)
    assert not razorpay.verify_payment_signature(order_id, "pay_other", signature)
    assert not razorpay.verify_payment_signature(order_id, payment_id, "deadbeef")
    assert not razorpay.verify_payment_signature("", payment_id, signature)


def test_reconcile_payment():
    assert razorpay.reconcile_payment({"status": "captured"})
    assert not razorpay.reconcile_payment({"status": "authorized"})
    assert not razorpay.reconcile_payment(
        {"status": "captured", "refund_status": "refunded"})
    assert not razorpay.reconcile_payment(None)


def test_razorpay_webhook_rejects_stale_created_at(monkeypatch):
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "rzp_test_webhook")
    import time
    from payments.gateway import verify_webhook

    old = int(time.time()) - 3600
    payload = b'{"event":"payment.captured","created_at":' + str(old).encode() + b'}'
    signature = hmac.new(b"rzp_test_webhook", payload, hashlib.sha256).hexdigest()
    assert not verify_webhook(
        "razorpay", payload, {"X-Razorpay-Signature": signature},
    )


def test_fetch_payment_uses_get(monkeypatch):
    captured = {}

    def fake_request(method, url, **kwargs):
        captured.update(method=method, url=url, auth=kwargs.get("auth"))
        return Response(data={"id": "pay_test_1", "status": "captured"})

    monkeypatch.setattr(razorpay.requests, "request", fake_request)
    assert razorpay.fetch_payment("pay_test_1")["status"] == "captured"
    assert captured["method"] == "GET"
    assert captured["url"].endswith("/pay_test_1")


def test_fetch_payment_rejects_path_shaped_id(monkeypatch):
    calls = []
    monkeypatch.setattr(razorpay.requests, "request", lambda *a, **k: calls.append(a))
    with pytest.raises(gateway.PaymentError):
        razorpay.fetch_payment("../orders/order_1")
    assert calls == []
