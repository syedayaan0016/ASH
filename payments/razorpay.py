"""Razorpay Orders API adapter (server-side only).

Uses plain ``requests`` with Basic Auth, matching Razorpay's documented REST
API, so no new Python dependency is added. All calls are guarded by the
shared test/live key gate in :mod:`payments.gateway`.

The frontend may receive only the public ``key_id``, order id, amount and
currency. The key secret and webhook secret are never returned or logged.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import uuid

import requests

from payments import gateway

ORDERS_API = "https://api.razorpay.com/v1/orders"
PAYMENTS_API = "https://api.razorpay.com/v1/payments"
CHECKOUT_SCRIPT = "https://checkout.razorpay.com/v1/checkout.js"
DEFAULT_CURRENCIES = "INR"
RECEIPT_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def _env(name, default=""):
    return os.getenv(name, default).strip()


def allowed_currencies():
    raw = _env("ASH_PAYMENTS_CURRENCIES", DEFAULT_CURRENCIES)
    codes = {item.strip().upper() for item in raw.split(",") if item.strip()}
    return codes or {DEFAULT_CURRENCIES}


def credentials():
    """Return (key_id, key_secret) after enforcing the environment gate."""
    key_id = _env("RAZORPAY_KEY_ID")
    key_secret = _env("RAZORPAY_KEY_SECRET")
    if not key_id or not key_secret:
        raise gateway.PaymentError("razorpay: key id/secret are not configured.")
    # Razorpay carries the test/live marker on the key ID, not the secret.
    gateway._check_key_safety("razorpay", key_id)
    return key_id, key_secret


def _request(method, url, *, key_id, key_secret, payload=None):
    try:
        return requests.request(
            method, url,
            auth=(key_id, key_secret),
            json=payload,
            timeout=gateway.TIMEOUT,
        )
    except requests.RequestException as error:
        raise gateway.PaymentError(gateway.sanitize(error)) from error


def _error(response):
    try:
        body = response.json()
    except ValueError:
        body = {}
    detail = body.get("error", {}) if isinstance(body, dict) else {}
    return gateway.sanitize(
        detail.get("description") or detail.get("reason") or "request failed"
    )


def create_order(amount_minor, currency, description="ASH support",
                 receipt=None):
    """Create an order server-side. Returns safe checkout metadata."""
    if not isinstance(amount_minor, int) or isinstance(amount_minor, bool) or amount_minor < 100:
        raise gateway.PaymentError("Amount must be an integer of at least 100 minor units.")
    currency = str(currency).strip().upper()
    if currency not in allowed_currencies():
        raise gateway.PaymentError(f"Currency {currency!r} is not allowed.")
    if not isinstance(description, str) or len(description) > 200:
        raise gateway.PaymentError("Description must be text of at most 200 chars.")

    key_id, key_secret = credentials()
    if receipt is None:
        receipt = "ash_" + uuid.uuid4().hex[:24]
    if not RECEIPT_RE.match(receipt):
        raise gateway.PaymentError("Receipt must be 1-40 ASCII letters, digits, _ or -.")

    response = _request(
        "POST", ORDERS_API, key_id=key_id, key_secret=key_secret,
        payload={
            "amount": amount_minor,
            "currency": currency,
            "receipt": receipt,
            "notes": {"app": "ASH", "purpose": description[:200]},
        },
    )
    if response.status_code >= 400:
        raise gateway.PaymentError("razorpay: " + _error(response))
    try:
        data = response.json()
    except ValueError as error:
        raise gateway.PaymentError("razorpay: invalid order response") from error

    order_id = str(data.get("id") or "")
    if not order_id.startswith("order_"):
        raise gateway.PaymentError("razorpay: unexpected order id in response.")
    if int(data.get("amount", -1)) != amount_minor:
        raise gateway.PaymentError("razorpay: order amount mismatch.")
    if str(data.get("currency", "")).upper() != currency:
        raise gateway.PaymentError("razorpay: order currency mismatch.")

    return {
        "provider": "razorpay",
        "order_id": order_id,
        "receipt": receipt,
        "amount_minor": amount_minor,
        "currency": currency,
        "key_id": key_id,
        "checkout_script": CHECKOUT_SCRIPT,
        "live": gateway.is_live_mode(),
    }


def verify_payment_signature(order_id, payment_id, signature):
    """HMAC-SHA256(order_id + '|' + payment_id, key_secret).

    ``order_id`` MUST be read from our server-side order record by the
    caller, never from the untrusted browser callback.
    """
    if not all(isinstance(value, str) and value.strip()
               for value in (order_id, payment_id, signature)):
        return False
    _, key_secret = credentials()
    expected = hmac.new(
        key_secret.encode(),
        f"{order_id}|{payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.strip().encode())


def fetch_order(order_id):
    """Fetch the authoritative order state from Razorpay."""
    key_id, key_secret = credentials()
    response = _request(
        "GET", f"{ORDERS_API}/{order_id}",
        key_id=key_id, key_secret=key_secret,
    )
    if response.status_code >= 400:
        raise gateway.PaymentError("razorpay: " + _error(response))
    try:
        return response.json()
    except ValueError as error:
        raise gateway.PaymentError("razorpay: invalid order response") from error


_PAYMENT_ID_RE = re.compile(r"pay_[A-Za-z0-9_]+")


def fetch_payment(payment_id):
    # The id is interpolated into the API URL: reject anything that could
    # traverse to another Razorpay endpoint with the merchant credentials.
    if not isinstance(payment_id, str) or not _PAYMENT_ID_RE.fullmatch(payment_id):
        raise gateway.PaymentError("razorpay: invalid payment id")
    key_id, key_secret = credentials()
    response = _request(
        "GET", f"{PAYMENTS_API}/{payment_id}",
        key_id=key_id, key_secret=key_secret,
    )
    if response.status_code >= 400:
        raise gateway.PaymentError("razorpay: " + _error(response))
    try:
        return response.json()
    except ValueError as error:
        raise gateway.PaymentError("razorpay: invalid payment response") from error


def reconcile_payment(payment):
    """Return True only for a captured payment with no refund or full reversal."""
    if not isinstance(payment, dict):
        return False
    status = str(payment.get("status", "")).lower()
    if status != "captured":
        return False
    return not bool(payment.get("refund_status"))
