"""Minimal loopback webhook receiver for payment providers.

It is intentionally separate from the Liquid Glass UI server: it must sit
behind an HTTPS tunnel for real providers, and it only accepts
signature-verified POSTs. It never echoes payloads or secrets.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from payments import orders, razorpay
from payments.gateway import PaymentError, verify_webhook
from payments.ledger import record_event

MAX_BODY = 64 * 1024
PROVIDERS = ("stripe", "razorpay", "mock")
PAID_EVENTS = {
    "checkout.session.completed", "payment_intent.succeeded",
    "payment.captured", "order.paid",
}


def _audit_payment(event):
    """Record a fixed-shape security event without ever affecting payment flow."""
    try:
        from core.security_audit import record_security_event
        record_security_event(event)
    except (ImportError, OSError, ValueError):
        pass


def _event_fields(payload):
    """Extract the few metadata fields the ledger stores."""
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if "type" in data and "data" in data:  # Stripe shape
        obj = (data.get("data") or {}).get("object") or {}
        amount = obj.get("amount_total", obj.get("amount"))
        return {
            "event_id": data.get("id", ""),
            "event_type": data.get("type", ""),
            "amount_minor": amount if isinstance(amount, int) else None,
            "currency": (obj.get("currency") or "").upper() or None,
            "status": "paid" if data.get("type") in PAID_EVENTS else "received",
            "order_id": obj.get("id", ""),
            "payment_id": obj.get("payment_intent", ""),
        }
    # Razorpay shape: prefer the payment entity, fall back to the order.
    entity = (((data.get("payload") or {}).get("payment") or {}).get("entity") or {})
    order_entity = (((data.get("payload") or {}).get("order") or {}).get("entity") or {})
    active = entity or order_entity
    amount = active.get("amount", active.get("amount_paid"))
    return {
        "event_id": data.get("event_id") or active.get("id", ""),
        "event_type": data.get("event") or "payment",
        "amount_minor": amount if isinstance(amount, int) else None,
        "currency": (active.get("currency") or "").upper() or None,
        "status": (
            "paid" if data.get("event") in PAID_EVENTS
            or str(active.get("status", "")).lower() in ("captured", "paid")
            else "received"
        ),
        "order_id": active.get("order_id") or (
            order_entity.get("id") if order_entity else ""),
        "payment_id": active.get("id") if entity else "",
    }


class WebhookHandler(BaseHTTPRequestHandler):
    server_version = "ASH-Payments/1"

    def log_message(self, format, *args):
        return

    def _reply(self, code, body=""):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _razorpay_paid(self, fields):
        """Reconcile with Razorpay and credit once. 500 means 'retry'."""
        order_id = fields.get("order_id") or ""
        payment_id = fields.get("payment_id") or ""
        if not order_id or not payment_id:
            self._reply(400, "missing order/payment")
            return False
        order = orders.get_order(order_id)
        if order is None:
            self._reply(500, "unknown order")
            return False
        already_paid = order["status"] == "paid"
        try:
            payment = razorpay.fetch_payment(payment_id)
        except PaymentError:
            self._reply(500, "reconciliation unavailable")
            return False
        if not razorpay.reconcile_payment(payment):
            self._reply(200, "ignored: payment not captured")
            return False
        if payment.get("order_id") != order_id:
            self._reply(400, "payment does not match order")
            return False
        try:
            orders.confirm_paid(
                order_id, payment_id,
                payment.get("amount"), payment.get("currency"),
                detail=f"webhook {fields.get('event_type')}",
            )
        except ValueError as error:
            self._reply(400, str(error)[:200])
            return False
        if not already_paid:
            _audit_payment("payment.webhook_reconciled")
        return True

    def do_POST(self):
        provider = self.path.rstrip("/").rsplit("/", 1)[-1]
        if provider not in PROVIDERS:
            self._reply(404, "unknown provider")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            self._reply(400, "invalid body size")
            return
        if length <= 0 or length > MAX_BODY:
            self._reply(400, "invalid body size")
            return
        payload = self.rfile.read(length)
        try:
            valid = verify_webhook(provider, payload, dict(self.headers.items()))
        except PaymentError:
            self._reply(400, "verification unavailable")
            return
        if not valid:
            self._reply(400, "invalid signature")
            return
        fields = _event_fields(payload)
        if not fields or not fields.get("event_id"):
            self._reply(400, "unsupported event")
            return

        if (provider == "razorpay" and fields.get("status") == "paid"
                and not self._razorpay_paid(fields)):
            return

        inserted = record_event(
            fields["event_id"], provider, fields["event_type"],
            amount_minor=fields.get("amount_minor"),
            currency=fields.get("currency"), status=fields.get("status"),
            order_id=fields.get("order_id"), payment_id=fields.get("payment_id"),
        )
        self._reply(200, "ok" if inserted else "duplicate")


def create_webhook_server(host="127.0.0.1", port=8766):
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("The payment webhook server only binds to loopback.")
    return ThreadingHTTPServer((host, port), WebhookHandler)


def main():
    server = create_webhook_server()
    print(f"ASH payments webhook: http://127.0.0.1:{server.server_port}")
    print("Expose it through an HTTPS tunnel for Stripe/Razorpay. Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
