"""Minimal loopback webhook receiver for payment providers.

It is intentionally separate from the Liquid Glass UI server: it must sit
behind an HTTPS tunnel for real providers, and it only accepts
signature-verified POSTs. It never echoes payloads or secrets.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from payments.gateway import PaymentError, verify_webhook
from payments.ledger import record_event

MAX_BODY = 64 * 1024
PROVIDERS = ("stripe", "razorpay", "mock")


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
            "status": "paid" if data.get("type") in (
                "checkout.session.completed", "payment_intent.succeeded",
            ) else "received",
        }
    # Razorpay shape
    entity = (((data.get("payload") or {}).get("payment") or {}).get("entity") or {})
    return {
        "event_id": data.get("event_id") or entity.get("id", ""),
        "event_type": data.get("event") or "payment",
        "amount_minor": entity.get("amount") if isinstance(entity.get("amount"), int) else None,
        "currency": (entity.get("currency") or "").upper() or None,
        "status": "paid" if entity.get("status") in ("captured", "authorized") else "received",
    }


class WebhookHandler(BaseHTTPRequestHandler):
    server_version = "ASH-Payments/1"

    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        return

    def _reply(self, code, body=""):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        provider = self.path.rstrip("/").rsplit("/", 1)[-1]
        if provider not in PROVIDERS:
            self._reply(404, "unknown provider")
            return
        length = int(self.headers.get("Content-Length") or 0)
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
        inserted = record_event(
            fields["event_id"], provider, fields["event_type"],
            amount_minor=fields.get("amount_minor"),
            currency=fields.get("currency"), status=fields.get("status"),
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
