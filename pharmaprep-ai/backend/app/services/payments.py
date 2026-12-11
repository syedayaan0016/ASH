"""Payment adapters. Sandbox is local-only; live capture is checked server-side."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import urllib.error
import urllib.request
import secrets
from typing import Protocol

from app.config import SANDBOX_SECRET, settings

ORDER_TTL_MINUTES = 20


class PaymentError(RuntimeError):
    pass


GatewayUnavailable = PaymentError


class PaymentProvider(Protocol):
    name: str
    def create_order(self, amount_paise: int, currency: str, receipt: str) -> dict: ...
    def verify(self, payload: dict) -> tuple[bool, str, str]: ...


class SandboxProvider:
    name = "sandbox"

    @staticmethod
    def signature_payload(order_id: str, payment_id: str, amount_paise: int) -> str:
        return f"{order_id}|{payment_id}|{int(amount_paise)}"

    @staticmethod
    def sign(payload: str, secret: str = SANDBOX_SECRET) -> str:
        return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()

    def create_order(self, amount_paise: int, currency: str, receipt: str) -> dict:
        return {"id": "sandbox_order_" + secrets.token_hex(10), "amount_paise": int(amount_paise),
                "currency": currency, "receipt": receipt, "mode": "sandbox"}

    def verify(self, payload: dict) -> tuple[bool, str, str]:
        order_id = str(payload.get("order_id", ""))
        payment_id = str(payload.get("payment_id", ""))
        amount = int(payload.get("amount_paise", 0))
        expected = self.sign(self.signature_payload(order_id, payment_id, amount))
        valid = bool(payment_id.startswith(("sandbox_pay_", "p_"))) and hmac.compare_digest(
            expected, str(payload.get("signature", "")))
        return valid, payment_id, "sandbox_ref_" + payment_id if valid else ""

    def verify_webhook(self, raw: bytes, signature: str):
        return False

    def refund(self, payment_ref: str, amount_paise: int, reason: str) -> str:
        return "sandbox_refund_" + secrets.token_hex(8)


class RazorpayProvider:
    name = "razorpay"
    BASE = "https://api.razorpay.com/v1"

    def __init__(self):
        self.key_id = settings.payment_key_id
        self.key_secret = settings.payment_key_secret
        self.webhook_secret = settings.payment_webhook_secret

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        if not self.key_id or not self.key_secret:
            raise PaymentError("Razorpay credentials are not configured")
        raw = json.dumps(body or {}).encode() if body is not None else None
        auth = base64.b64encode(f"{self.key_id}:{self.key_secret}".encode()).decode()
        req = urllib.request.Request(self.BASE + path, data=raw, method=method,
            headers={"Authorization": "Basic " + auth, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                return json.loads(response.read().decode())
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise PaymentError("payment provider request failed") from exc

    def create_order(self, amount_paise: int, currency: str, receipt: str) -> dict:
        order = self._request("POST", "/orders", {"amount": int(amount_paise), "currency": currency, "receipt": receipt})
        return {"id": order["id"], "amount_paise": int(order["amount"]), "currency": order["currency"],
                "receipt": order.get("receipt", receipt), "mode": "live"}

    def verify(self, payload: dict) -> tuple[bool, str, str]:
        order_id, payment_id = str(payload.get("order_id", "")), str(payload.get("payment_id", ""))
        expected = hmac.new(self.key_secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
        if not self.key_secret or not hmac.compare_digest(expected, str(payload.get("signature", ""))):
            return False, payment_id, ""
        payment = self._request("GET", "/payments/" + payment_id)
        expected_amount = int(payload.get("amount_paise", 0))
        valid = payment.get("status") == "captured" and int(payment.get("amount", -1)) == expected_amount and payment.get("order_id") == order_id
        return valid, payment_id, str(payment.get("acquirer_data", {}).get("rrn", payment_id)) if valid else ""

    def verify_webhook(self, raw: bytes, signature: str):
        if not self.webhook_secret:
            return False
        expected = hmac.new(self.webhook_secret.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature or ""):
            return False
        try:
            return json.loads(raw.decode())
        except (UnicodeDecodeError, ValueError):
            return False

    def verify_capture(self, payment_id: str, amount_rupees: float) -> bool:
        payment = self._request("GET", "/payments/" + payment_id)
        return (payment.get("status") == "captured"
                and int(payment.get("amount", -1)) == int(round(amount_rupees * 100)))

    def create_refund(self, payment_id: str, amount_rupees: float, reason: str) -> dict:
        return self._request("POST", f"/payments/{payment_id}/refund", {
            "amount": int(round(amount_rupees * 100)), "notes": {"reason": reason[:200]},
        })


class DisabledGateway:
    name = "none"

    def create_order(self, amount: float, currency: str, receipt: str) -> dict:
        raise PaymentError("No payment gateway is configured")

    def verify_webhook(self, raw: bytes, signature: str) -> bool:
        return False

    def verify_capture(self, payment_id: str, amount: float) -> bool:
        return False

    def refund(self, payment_id: str, amount: float, reason: str) -> dict:
        raise PaymentError("No payment gateway is configured")


class ProductionRazorpayGateway(RazorpayProvider):
    """Adapter for the FastAPI schema (rupees in, gateway paise on the wire)."""
    def create_order(self, amount: float, currency: str, receipt: str) -> dict:
        order = self._request("POST", "/orders", {
            "amount": int(round(amount * 100)), "currency": currency, "receipt": receipt,
        })
        return {"id": order["id"], "checkout_url": None}

    def refund(self, payment_id: str, amount: float, reason: str) -> dict:
        return self.create_refund(payment_id, amount, reason)


def active_provider_name() -> str:
    if settings.payment_provider == "razorpay" and settings.payment_key_id and settings.payment_key_secret:
        return "razorpay"
    try:
        from app.db import config_map
        return "sandbox" if config_map().get("payment_provider", "sandbox") != "razorpay" else "sandbox"
    except Exception:
        return "sandbox"


def provider(name: str):
    if name == "sandbox":
        return SandboxProvider()
    if name == "razorpay":
        return RazorpayProvider()
    raise PaymentError("unknown payment provider")


def get_payment_provider():
    if (settings.payment_provider == "razorpay" and settings.payment_key_id
            and settings.payment_key_secret and settings.payment_webhook_secret):
        return ProductionRazorpayGateway()
    return DisabledGateway()
