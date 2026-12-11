"""Payment gateway adapter. Server-side verification only; the browser never confirms a paid entitlement."""
import hashlib
import hmac
from typing import Protocol

import httpx

from app.config import settings


class GatewayUnavailable(RuntimeError):
    pass


class PaymentProvider(Protocol):
    name: str

    def create_order(self, amount: float, currency: str, receipt: str) -> dict:
        ...

    def verify_webhook(self, raw_body: bytes, signature: str) -> bool:
        ...

    def verify_capture(self, payment_id: str, amount: float) -> bool:
        ...

    def refund(self, payment_id: str, amount: float, reason: str) -> dict:
        ...


class DisabledProvider:
    name = "none"

    def create_order(self, amount: float, currency: str, receipt: str) -> dict:
        raise GatewayUnavailable(
            "No payment gateway is configured. The owner must configure sandbox credentials "
            "before paid checkouts can be created."
        )

    def verify_webhook(self, raw_body: bytes, signature: str) -> bool:
        return False

    def verify_capture(self, payment_id: str, amount: float) -> bool:
        return False

    def refund(self, payment_id: str, amount: float, reason: str) -> dict:
        raise GatewayUnavailable("No payment gateway is configured.")


class RazorpayProvider:
    name = "razorpay"
    BASE = "https://api.razorpay.com/v1"

    def __init__(self, key_id: str, key_secret: str, webhook_secret: str):
        self.auth = (key_id, key_secret)
        self.webhook_secret = webhook_secret

    def create_order(self, amount: float, currency: str, receipt: str) -> dict:
        with httpx.Client(timeout=20.0) as client:
            response = client.post(
                f"{self.BASE}/orders",
                auth=self.auth,
                json={"amount": int(round(amount * 100)), "currency": currency, "receipt": receipt},
            )
            response.raise_for_status()
            return response.json()

    def verify_webhook(self, raw_body: bytes, signature: str) -> bool:
        expected = hmac.new(
            self.webhook_secret.encode(), raw_body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature or "")

    def verify_capture(self, payment_id: str, amount: float) -> bool:
        with httpx.Client(timeout=20.0) as client:
            response = client.get(f"{self.BASE}/payments/{payment_id}", auth=self.auth)
            response.raise_for_status()
            data = response.json()
        return (
            data.get("status") == "captured"
            and abs(float(data.get("amount", 0)) / 100 - amount) < 0.01
            and not data.get("refund_status")
        )

    def refund(self, payment_id: str, amount: float, reason: str) -> dict:
        with httpx.Client(timeout=20.0) as client:
            response = client.post(
                f"{self.BASE}/payments/{payment_id}/refund",
                auth=self.auth,
                json={"amount": int(round(amount * 100)), "notes": {"reason": reason}},
            )
            response.raise_for_status()
            return response.json()


def get_payment_provider() -> PaymentProvider:
    if (
        settings.payment_provider == "razorpay"
        and settings.payment_key_id
        and settings.payment_key_secret
        and settings.payment_webhook_secret
    ):
        return RazorpayProvider(
            settings.payment_key_id, settings.payment_key_secret, settings.payment_webhook_secret
        )
    return DisabledProvider()
