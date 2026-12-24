"""Provider-agnostic payment gateway for ASH.

Security stance:
- Hosted checkout only: ASH never sees or stores card numbers (no PAN data),
  which keeps it out of PCI-DSS cardholder scope.
- Secrets come from the environment and are never logged or returned.
- Webhooks are verified with HMAC before anything is recorded.
- Live mode requires an explicit opt-in AND a live-looking key; test keys
  are the default.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid

import requests

STRIPE_API = "https://api.stripe.com/v1/checkout/sessions"
RAZORPAY_API = "https://api.razorpay.com/v1/payment_links"
TIMEOUT = 20
MAX_SKEW_SECONDS = 300

PROVIDERS = ("stripe", "razorpay", "mock")


class PaymentError(Exception):
    """Payment failure with a safe, secret-free message."""


def _env(name, default=""):
    return os.getenv(name, default).strip()


def sanitize(value):
    """Keep the shape of an error but never echo credentials."""
    text = str(value)
    for secret in (
        _env("STRIPE_SECRET_KEY"),
        _env("STRIPE_WEBHOOK_SECRET"),
        _env("RAZORPAY_KEY_SECRET"),
        _env("RAZORPAY_WEBHOOK_SECRET"),
    ):
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return text[:500]


def is_live_mode():
    return _env("ASH_PAYMENTS_LIVE") in ("1", "true", "yes", "on")


def _looks_live_key(provider, key):
    if provider == "stripe":
        return key.startswith(("sk_live_", "rk_live_"))
    if provider == "razorpay":
        return key.startswith("rzp_live_")
    return False


def _looks_test_key(provider, key):
    if provider == "stripe":
        return key.startswith(("sk_test_", "rk_test_"))
    if provider == "razorpay":
        return key.startswith("rzp_test_")
    return False


def payment_config():
    """Read payment settings from the environment without exposing secrets."""
    provider = _env("ASH_PAYMENTS_PROVIDER", "mock").lower()
    if provider not in PROVIDERS:
        raise PaymentError(f"Unknown payment provider: {provider}")
    return {
        "provider": provider,
        "currency": _env("ASH_PAYMENTS_CURRENCY", "INR").upper(),
        "amount_minor": int(_env("ASH_PAYMENTS_AMOUNT_MINOR", "1000") or 1000),
        "live": is_live_mode(),
        "stripe_key_set": bool(_env("STRIPE_SECRET_KEY")),
        "stripe_webhook_set": bool(_env("STRIPE_WEBHOOK_SECRET")),
        "razorpay_key_set": bool(_env("RAZORPAY_KEY_ID") and _env("RAZORPAY_KEY_SECRET")),
        "razorpay_webhook_set": bool(_env("RAZORPAY_WEBHOOK_SECRET")),
    }


def _check_key_safety(provider, secret):
    if not secret:
        raise PaymentError(f"{provider}: payment key is not configured.")
    if is_live_mode():
        if not _looks_live_key(provider, secret):
            raise PaymentError(
                f"{provider}: live mode is on but the key is not a live key."
            )
    elif not _looks_test_key(provider, secret):
        raise PaymentError(
            f"{provider}: refusing a non-test key while live mode is off."
        )


def create_checkout(amount_minor, currency, description,
                    success_url, cancel_url=None, customer_email=None):
    """Create a hosted checkout session. Returns a safe dict (no secrets)."""
    if not isinstance(amount_minor, int) or amount_minor < 100:
        raise PaymentError("Amount must be an integer of at least 100 minor units.")
    if not str(success_url).startswith(("http://127.0.0.1", "http://localhost", "https://")):
        raise PaymentError("Success URL must be loopback HTTP or HTTPS.")
    config = payment_config()
    provider = config["provider"]

    if provider == "mock":
        session_id = "mock_" + uuid.uuid4().hex[:16]
        return {
            "provider": "mock",
            "id": session_id,
            "url": f"{success_url}?mock_session={session_id}",
            "live": False,
        }

    if provider == "stripe":
        secret = _env("STRIPE_SECRET_KEY")
        _check_key_safety("stripe", secret)
        form = {
            "mode": "payment",
            "success_url": success_url,
            "line_items[0][quantity]": "1",
            "line_items[0][price_data][currency]": currency.lower(),
            "line_items[0][price_data][unit_amount]": str(amount_minor),
            "line_items[0][price_data][product_data][name]": description or "ASH support",
        }
        if cancel_url:
            form["cancel_url"] = cancel_url
        if customer_email:
            form["customer_email"] = customer_email
        try:
            response = requests.post(
                STRIPE_API, data=form,
                headers={
                    "Authorization": f"Bearer {secret}",
                    "Idempotency-Key": uuid.uuid4().hex,
                },
                timeout=TIMEOUT,
            )
        except requests.RequestException as error:
            raise PaymentError(sanitize(error)) from error
        data = response.json() if response.content else {}
        if response.status_code >= 400:
            raise PaymentError(
                "stripe: " + sanitize(data.get("error", {}).get("message", "request failed"))
            )
        return {"provider": "stripe", "id": data.get("id", ""),
                "url": data.get("url", ""), "live": is_live_mode()}

    # razorpay — Orders API via the dedicated adapter (no extra dependency).
    from payments import razorpay as rzp

    order = rzp.create_order(amount_minor, currency, description, receipt=None)
    return {
        "provider": "razorpay",
        "id": order["order_id"],
        "order_id": order["order_id"],
        "receipt": order["receipt"],
        "amount_minor": order["amount_minor"],
        "currency": order["currency"],
        "url": f"/pay/razorpay?order={order['order_id']}",
        "live": order["live"],
    }


def _header(headers, name):
    for key, value in (headers or {}).items():
        if key.lower() == name.lower():
            return value
    return ""


def verify_webhook(provider, payload, headers, now=None):
    """Verify a webhook signature over the exact raw body bytes."""
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    if not isinstance(payload, (bytes, bytearray)):
        raise PaymentError("Webhook payload must be raw bytes.")
    payload = bytes(payload)
    now = int(time.time()) if now is None else int(now)

    if provider == "stripe":
        secret = _env("STRIPE_WEBHOOK_SECRET")
        if not secret:
            raise PaymentError("stripe: webhook secret is not configured.")
        header = _header(headers, "Stripe-Signature")
        parts = dict(
            item.split("=", 1) for item in header.split(",") if "=" in item
        )
        timestamp, signature = parts.get("t", ""), parts.get("v1", "")
        if not timestamp.isdigit() or not signature:
            return False
        if abs(now - int(timestamp)) > MAX_SKEW_SECONDS:
            return False
        expected = hmac.new(
            secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected.encode(), signature.encode())

    if provider == "razorpay":
        secret = _env("RAZORPAY_WEBHOOK_SECRET")
        if not secret:
            raise PaymentError("razorpay: webhook secret is not configured.")
        signature = _header(headers, "X-Razorpay-Signature")
        if not signature:
            return False
        expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected.encode(), signature.encode()):
            return False
        # Razorpay does not put a timestamp in the signature header, but its
        # payload carries `created_at`. Bound replay exposure to 5 minutes.
        try:
            created = json.loads(payload.decode("utf-8")).get("created_at")
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            return False
        if isinstance(created, str) and created.isdigit():
            created = int(created)
        if not isinstance(created, int) or abs(now - created) > MAX_SKEW_SECONDS:
            return False
        return True

    if provider == "mock":
        # No default secret: a predictable one lets anyone who reaches the
        # webhook port forge events. The mock provider is for explicit tests.
        secret = _env("ASH_MOCK_WEBHOOK_SECRET")
        if not secret:
            raise PaymentError("mock: webhook secret is not configured.")
        signature = _header(headers, "X-Mock-Signature")
        if not signature:
            return False
        expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected.encode(), signature.encode())

    raise PaymentError(f"Unknown payment provider: {provider}")
