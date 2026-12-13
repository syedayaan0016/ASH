"""Zero-dependency, loopback-only HTTP interface for ASH v0.9.

No external packages, no cloud service and no device permissions are required.
The UI is served from ``ash_ui/web/index.html`` with stdlib ``http.server``.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse, urlsplit

import dev
from automation.approval import decide_proposal, read_proposal, review_proposals
from automation.task_manager import add_task
from core import __version__
from core.assistant import LAST_CONTEXT, chat, handle_memory_command
from core.memory import list_memories, load_profile

WEB_DIR = Path(__file__).resolve().parent / "web"
MAX_BODY = 16_000
SESSION_TOKEN = secrets.token_urlsafe(24)
_IMAGE_CALLS = {}
_IMAGE_LOCK = threading.Lock()
IMAGE_RATE_LIMIT = 2
IMAGE_RATE_WINDOW = 60
# Loopback names only: a rebound DNS name must never reach this server.
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; manifest-src 'self'; "
    "worker-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


def _hostname(value: str) -> str:
    """Hostname of a Host header or Origin URL, or '' when unparseable."""
    if not value:
        return ""
    try:
        parsed = urlsplit(value if "://" in value else "//" + value)
        return parsed.hostname or ""
    except ValueError:
        return ""



CHECKOUT_CSP = (
    "default-src 'self'; script-src 'self' https://checkout.razorpay.com; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data: https://*.razorpay.com; "
    "connect-src 'self'; frame-src https://checkout.razorpay.com https://api.razorpay.com; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


def checkout_csp(nonce: str) -> str:
    """Per-response CSP: external provider script + nonce-pinned inline code."""
    return CHECKOUT_CSP.replace(
        "script-src 'self' https://checkout.razorpay.com",
        f"script-src 'self' 'nonce-{nonce}' https://checkout.razorpay.com",
        1,
    )


def checkout_html(order: dict, nonce: str = "") -> str:
    """Dedicated page for Razorpay Checkout.

    This is the ONLY page allowed to load the provider script; the main
    Liquid Glass UI keeps its strict ``script-src 'self'`` policy.
    """
    safe = json.dumps(order).replace("<", "\\u003c")
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ASH Pay</title>
<style>
 body{margin:0;min-height:100vh;display:grid;place-items:center;background:#050b14;
 color:#e8f1ff;font:16px/1.5 system-ui,sans-serif;padding:20px}
 .card{max-width:420px;width:100%;padding:28px;border-radius:22px;
 background:rgba(20,32,52,.6);border:1px solid rgba(90,170,255,.3);text-align:center}
 button{min-height:48px;padding:0 28px;border-radius:999px;border:1px solid #5aaaff;
 background:linear-gradient(180deg,#12365e,#0a1f36);color:#dcecff;font:600 16px inherit;cursor:pointer}
 #status{margin-top:16px;color:#9fb4cf;min-height:24px}
</style></head><body><main class="card">
<h1>ASH Pay</h1><p id="amount"></p>
<button id="pay" type="button">Pay with Razorpay</button>
<div id="status">Opening secure checkout…</div>
</main>
<script nonce="__NONCE__" src="https://checkout.razorpay.com/v1/checkout.js"></script>
<script nonce="__NONCE__">
const order = __ORDER__;
document.getElementById('amount').textContent =
  (order.amount_minor / 100).toFixed(2) + ' ' + order.currency;
const status = document.getElementById('status');
function fail(message) { status.innerHTML = message + ' <button type="button" id="retry">Retry</button>'; wireRetry(); }
function wireRetry() {
  const button = document.getElementById('retry');
  if (!button) return;
  button.addEventListener('click', async () => {
    status.textContent = 'Preparing a new order…';
    try {
      const res = await fetch('/api/payments/retry', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({order_id: order.order_id})
      });
      const data = await res.json();
      if (res.ok) location.href = data.url;
      else status.textContent = data.error || 'Retry unavailable.';
    } catch (error) { status.textContent = 'Retry unavailable.'; }
  });
}
if (!window.Razorpay) { fail('Checkout could not load. Check your connection.'); }
else {
  const rzp = new Razorpay({
    key: order.key_id,
    amount: order.amount_minor,
    currency: order.currency,
    name: 'ASH',
    description: 'Support ASH',
    order_id: order.order_id,
    theme: { color: '#2f81f7' },
    modal: {
      ondismiss: async () => {
        status.textContent = 'Checkout closed. Cancelling the order…';
        try {
          await fetch('/api/payments/cancel', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({order_id: order.order_id})
          });
        } catch (error) { /* The order stays attemptable; retry is still possible. */ }
        status.innerHTML = 'Checkout closed. <button type="button" id="retry">Retry payment</button>';
        wireRetry();
      }
    },
    handler: async (response) => {
      status.textContent = 'Verifying payment…';
      try {
        const res = await fetch('/api/payments/verify', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            order_id: order.order_id,
            razorpay_payment_id: response.razorpay_payment_id,
            razorpay_signature: response.razorpay_signature
          })
        });
        const data = await res.json();
        status.textContent = res.ok ? 'Payment verified. Thank you!'
                                    : ((data.error || 'Verification failed.') + ' <button type="button" id="retry">Retry</button>');
        if (!res.ok) wireRetry();
      } catch (error) { fail('Verification unavailable.'); }
    }
  });
  document.getElementById('pay').addEventListener('click', () => rzp.open());
  document.getElementById('pay').click();
}
</script></body></html>
""".replace("__ORDER__", safe).replace("__NONCE__", nonce)


def index_html() -> str:
    return (WEB_DIR / "index.html").read_text(encoding="utf-8")


def status_payload() -> dict:
    try:
        counts = {
            "jobs": len(dev.list_jobs()),
            "tasks": len(dev.list_tasks()),
            "workers": len(dev.list_workers()),
        }
        divergences = {
            "tasks": dev.task_divergences(),
            "jobs": dev.job_divergences(),
        }
        state_error = None
    except (ValueError, OSError) as error:
        # Corrupt runtime state must not take the whole UI offline.
        counts = {"jobs": 0, "tasks": 0, "workers": 0}
        divergences = {"tasks": [], "jobs": []}
        state_error = str(error)[:300]
    return {
        "version": __version__,
        "release": "Liquid Glass",
        "providers": dev.available_providers(),
        "provider_status": dev.provider_status(),
        "counts": counts,
        "divergences": divergences,
        "state_error": state_error,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = f"ASH/{__version__}"

    def log_message(self, format, *args):
        """Keep the terminal clean; the UI does not need request logs."""

    def _send(self, code: int, body, content_type: str,
              csp: str = CONTENT_SECURITY_POLICY):
        data = body.encode("utf-8") if isinstance(body, str) else bytes(body)
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if self.headers.get("Origin") == "null" and self._host_allowed():
            # The offline file:// page needs to poll /api/status to reconnect.
            self.send_header("Access-Control-Allow-Origin", "null")
        self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        self.wfile.write(data)

    def _host_allowed(self) -> bool:
        return _hostname(self.headers.get("Host", "")) in ALLOWED_HOSTS

    def _origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        try:
            parsed_origin = urlsplit(origin)
            parsed_host = urlsplit("//" + self.headers.get("Host", ""))
            origin_port = parsed_origin.port or (443 if parsed_origin.scheme == "https" else 80)
            host_port = parsed_host.port or 80
        except ValueError:
            return False
        return (
            parsed_origin.scheme == "http"
            and parsed_origin.hostname in ALLOWED_HOSTS
            and parsed_origin.hostname == parsed_host.hostname
            and origin_port == host_port
        )

    def _reject_cross_site(self) -> bool:
        """Return True (and answer 403/415) when the request must not be handled."""
        if not self._host_allowed():
            self._json(403, {"error": "forbidden host"})
            return True
        return False

    def _json(self, code: int, payload: dict):
        self._send(code, json.dumps(payload), "application/json; charset=utf-8")

    def _collection(self, key: str, loader, empty):
        """Answer with live backend data, or an empty list plus a warning."""
        try:
            self._json(200, {key: loader()})
        except (OSError, ValueError) as error:
            self._json(200, {key: empty, "warning": str(error)})

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            return None
        if length <= 0 or length > MAX_BODY:
            return None
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return payload if isinstance(payload, dict) else None

    def do_GET(self):
        if self._reject_cross_site():
            return
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, index_html().replace("__ASH_TOKEN__", SESSION_TOKEN),
                       "text/html; charset=utf-8")
        elif path == "/app.js":
            self._send(
                200,
                (WEB_DIR / "app.js").read_text(encoding="utf-8"),
                "application/javascript; charset=utf-8",
            )
        elif path == "/manifest.webmanifest":
            self._send(
                200,
                (WEB_DIR / "manifest.webmanifest").read_text(encoding="utf-8"),
                "application/manifest+json; charset=utf-8",
            )
        elif path == "/sw.js":
            self._send(
                200,
                (WEB_DIR / "sw.js").read_text(encoding="utf-8"),
                "application/javascript; charset=utf-8",
            )
        elif path in ("/icon-192.png", "/icon-512.png"):
            self._send(200, (WEB_DIR / path.lstrip("/")).read_bytes(), "image/png")
        elif path == "/api/status":
            self._json(200, status_payload())
        elif path == "/api/payments/config":
            from payments.gateway import payment_config
            try:
                config = payment_config()
                self._json(200, {
                    "provider": config["provider"],
                    "currency": config["currency"],
                    "amount_minor": config["amount_minor"],
                    "live": config["live"],
                })
            except Exception as error:
                self._json(200, {"provider": "unavailable", "error": str(error)[:200]})
        elif path == "/api/capabilities":
            from providers.capabilities import all_capabilities
            self._json(200, all_capabilities())
        elif path == "/api/personality":
            from core.personality import public_profile
            self._json(200, public_profile())
        elif path.startswith("/generated/"):
            name = path.rsplit("/", 1)[-1]
            if not name or "/" in name or ".." in name or not name.endswith((".png", ".jpg", ".jpeg")):
                self._json(400, {"error": "invalid image name"})
                return
            from providers.images import OUTPUT_DIR
            target = (OUTPUT_DIR / name).resolve()
            try:
                target.relative_to(OUTPUT_DIR.resolve())
            except ValueError:
                self._json(400, {"error": "invalid image path"})
                return
            if not target.is_file():
                self._json(404, {"error": "image not found"})
                return
            content_type = "image/jpeg" if name.lower().endswith((".jpg", ".jpeg")) else "image/png"
            self._send(200, target.read_bytes(), content_type)
        elif path == "/api/payments/status":
            from payments.ledger import list_events
            from payments.orders import get_order, order_events
            order_id = parse_qs(urlsplit(self.path).query).get("order", [""])[0]
            order = get_order(order_id) if order_id else None
            if order is None:
                self._json(404, {"error": "unknown payment order"})
            else:
                events = [
                    event for event in list_events(limit=200)
                    if event.get("order_id") == order["order_id"]
                ]
                self._json(200, {
                    "order": order,
                    "transitions": order_events(order["order_id"]),
                    "events": events,
                })
        elif path == "/pay/razorpay":
            from payments.orders import get_order
            order_id = parse_qs(urlsplit(self.path).query).get("order", [""])[0]
            order = get_order(order_id) if order_id else None
            if order is None:
                self._json(404, {"error": "unknown payment order"})
            elif order["provider"] != "razorpay":
                self._json(400, {"error": "not a Razorpay order"})
            else:
                from payments.gateway import payment_config
                key_id = os.getenv("RAZORPAY_KEY_ID", "").strip()
                checkout = {
                    "order_id": order["order_id"],
                    "amount_minor": order["amount_minor"],
                    "currency": order["currency"],
                    "key_id": key_id,
                }
                nonce = secrets.token_urlsafe(16)
                self._send(200, checkout_html(checkout, nonce),
                           "text/html; charset=utf-8", csp=checkout_csp(nonce))
        elif path == "/api/trace":
            self._json(200, dict(LAST_CONTEXT))
        elif path == "/api/memory":
            if self.headers.get("X-ASH-Token", "") != SESSION_TOKEN:
                self._json(401, {"error": "Missing or invalid session token."})
                return
            try:
                self._json(200, {
                    "items": list_memories(),
                    "enabled": bool(load_profile().get("enabled", False)),
                })
            except (OSError, ValueError) as error:
                self._json(200, {"items": [], "warning": str(error)})
        elif path == "/api/workers":
            self._collection("workers", dev.list_workers, {})
        elif path == "/api/tasks":
            self._collection("tasks", dev.list_tasks, [])
        elif path == "/api/jobs":
            self._collection("jobs", dev.list_jobs, [])
        elif path == "/api/proposals":
            self._collection("proposals", review_proposals, [])
        elif path == "/api/proposals/content":
            file = parse_qs(urlsplit(self.path).query).get("file", [""])[0]
            try:
                content = read_proposal(file)
                content["review_token"] = hashlib.sha256(
                    (SESSION_TOKEN + content["file"]).encode()
                ).hexdigest()[:32]
                self._json(200, content)
            except (OSError, ValueError) as error:
                self._json(400, {"error": str(error)})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if self._reject_cross_site():
            return
        if self.headers.get("Sec-Fetch-Site", "") == "cross-site":
            self._json(403, {"reply": "Cross-site request rejected."})
            return
        if not self._origin_allowed():
            self._json(403, {"reply": "Cross-origin request rejected."})
            return
        content_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if content_type != "application/json":
            self._json(415, {"reply": "Content-Type must be application/json."})
            return
        path = urlparse(self.path).path
        if self.headers.get("X-ASH-Token", "") != SESSION_TOKEN:
            self._json(401, {"error": "Missing or invalid session token."})
            return
        payload = self._read_json()
        if payload is None:
            self._json(400, {"reply": "Invalid request."})
            return

        if path == "/api/payments/order":
            from payments.gateway import PaymentError, create_checkout, payment_config
            from payments.orders import create_order_record
            try:
                config = payment_config()
                if config["provider"] != "razorpay":
                    self._json(400, {"error": "Razorpay is not the active provider."})
                    return
                session = create_checkout(
                    config["amount_minor"], config["currency"], "ASH support",
                    success_url=f"http://127.0.0.1:{self.server.server_port}/?paid=1",
                )
                create_order_record(
                    session["order_id"], "razorpay",
                    session["amount_minor"], session["currency"],
                    receipt=session["receipt"],
                )
                self._json(200, {
                    "provider": "razorpay",
                    "order_id": session["order_id"],
                    "url": session["url"],
                    "amount_minor": session["amount_minor"],
                    "currency": session["currency"],
                    "live": session["live"],
                })
            except (PaymentError, ValueError) as error:
                self._json(400, {"error": str(error)[:300]})
            return

        if path == "/api/payments/verify":
            from payments.gateway import PaymentError
            from payments.ledger import record_event
            from payments.orders import confirm_paid, get_order
            from payments.razorpay import (
                fetch_payment,
                reconcile_payment,
                verify_payment_signature,
            )
            order_id = payload.get("order_id")
            payment_id = payload.get("razorpay_payment_id")
            signature = payload.get("razorpay_signature")
            if not all(isinstance(value, str) and value.strip()
                       for value in (order_id, payment_id, signature)):
                self._json(400, {"error": "Missing payment verification fields."})
                return
            order = get_order(order_id) if order_id else None
            if order is None or order["provider"] != "razorpay":
                self._json(400, {"error": "Unknown payment order."})
                return
            try:
                if not verify_payment_signature(order["order_id"], payment_id, signature):
                    self._json(400, {"error": "Invalid payment signature."})
                    return
                # The browser callback is not authoritative: ask Razorpay for
                # the payment before granting anything.
                try:
                    payment = fetch_payment(payment_id)
                except PaymentError:
                    self._json(503, {"error": "Payment status unavailable; retry."})
                    return
                if not reconcile_payment(payment):
                    self._json(400, {"error": "Payment is not captured."})
                    return
                if (payment.get("amount") != order["amount_minor"]
                        or str(payment.get("currency", "")).upper() != order["currency"]):
                    self._json(400, {"error": "Payment does not match the order."})
                    return
                updated = confirm_paid(
                    order["order_id"], payment_id,
                    order["amount_minor"], order["currency"],
                    detail="checkout callback verified",
                )
                record_event(
                    f"verify_{payment_id}", "razorpay", "payment.verified",
                    amount_minor=updated["amount_minor"], currency=updated["currency"],
                    status="paid", order_id=updated["order_id"], payment_id=payment_id,
                )
                self._json(200, {
                    "status": "paid", "order_id": updated["order_id"],
                    "payment_id": payment_id,
                })
            except (PaymentError, ValueError) as error:
                self._json(400, {"error": str(error)[:300]})
            return

        if path == "/api/personality":
            from core.personality import save_personality
            try:
                profile = save_personality(payload)
            except ValueError as error:
                self._json(400, {"error": str(error)[:300]})
                return
            self._json(200, {"personality": profile})
            return

        if path == "/api/images/generate":
            from providers.images import ImageError, generate_image
            if self.headers.get("X-ASH-Token", "") != SESSION_TOKEN:
                self._json(401, {"error": "Missing or invalid session token."})
                return
            now = time.monotonic()
            with _IMAGE_LOCK:
                recent = [
                    stamp for stamp in _IMAGE_CALLS.get(SESSION_TOKEN, [])
                    if now - stamp < IMAGE_RATE_WINDOW
                ]
                if len(recent) >= IMAGE_RATE_LIMIT:
                    self._json(429, {"error": "Image rate limit reached; try again shortly."})
                    return
                recent.append(now)
                _IMAGE_CALLS[SESSION_TOKEN] = recent
            if payload.get("confirm") is not True:
                self._json(400, {"error": "Image generation spends paid credits; confirm explicitly."})
                return
            prompt = payload.get("prompt")
            size = payload.get("size", "1024x1024")
            provider = payload.get("provider")
            try:
                result = generate_image(prompt, size=size, provider=provider)
            except (ImageError, ValueError) as error:
                self._json(400, {"error": str(error)[:300]})
                return
            self._json(200, result)
            return

        if path == "/api/payments/cancel":
            from payments.gateway import PaymentError
            from payments.orders import cancel_order, get_order
            order_id = payload.get("order_id")
            order = get_order(order_id) if isinstance(order_id, str) else None
            if order is None:
                self._json(404, {"error": "unknown payment order"})
                return
            try:
                updated = cancel_order(order["order_id"], detail="cancelled in checkout")
            except (PaymentError, ValueError) as error:
                self._json(400, {"error": str(error)[:300]})
                return
            self._json(200, {"status": updated["status"], "order_id": updated["order_id"]})
            return

        if path == "/api/payments/retry":
            from payments.gateway import PaymentError, create_checkout
            from payments.orders import create_order_record, get_order
            order_id = payload.get("order_id")
            order = get_order(order_id) if isinstance(order_id, str) else None
            if order is None:
                self._json(404, {"error": "unknown payment order"})
                return
            if order["status"] not in {"failed", "cancelled", "expired"}:
                self._json(400, {"error": "Only failed or cancelled orders can be retried."})
                return
            try:
                session = create_checkout(
                    order["amount_minor"], order["currency"], "ASH support",
                    success_url=f"http://127.0.0.1:{self.server.server_port}/?paid=1",
                )
                create_order_record(
                    session["order_id"], "razorpay",
                    session["amount_minor"], session["currency"],
                    receipt=session["receipt"],
                )
            except (PaymentError, ValueError) as error:
                self._json(400, {"error": str(error)[:300]})
                return
            self._json(200, {
                "order_id": session["order_id"],
                "url": session["url"],
                "amount_minor": session["amount_minor"],
                "currency": session["currency"],
            })
            return

        if path == "/api/chat":
            message = payload.get("message")
            if not isinstance(message, str) or not message.strip():
                self._json(400, {"reply": "Please type a message."})
                return
            message = message.strip()[:MAX_BODY]
            try:
                reply = chat(message)
            except Exception as error:
                reply = f"ASH could not complete that request: {type(error).__name__}"
            self._json(200, {"reply": reply})
            return

        if path == "/api/memory":
            command = payload.get("command")
            if not isinstance(command, str) or not command.strip():
                self._json(400, {"reply": "Please provide a memory command."})
                return
            command = command.strip()[:MAX_BODY]
            try:
                reply = handle_memory_command("/memory " + command)
                items = list_memories()
            except (OSError, ValueError) as error:
                reply = f"Memory error: {error}"
                items = []
            self._json(200, {"reply": reply, "items": items})
            return

        if path == "/api/proposals/decide":
            file = payload.get("file")
            decision = payload.get("decision")
            review_token = payload.get("review_token")
            expected = hashlib.sha256(
                (SESSION_TOKEN + str(file)).encode()
            ).hexdigest()[:32]
            if (not isinstance(file, str) or decision not in {"approved", "rejected"}
                    or not hmac.compare_digest(str(review_token or ""), expected)):
                self._json(400, {"error": "file, decision and a matching review_token are required"})
                return
            try:
                record = decide_proposal(file, decision)
            except (OSError, ValueError) as error:
                self._json(400, {"error": str(error)})
                return
            self._json(200, {"decision": record})
            return

        if path == "/api/tasks":
            title = payload.get("title")
            description = payload.get("description", "")
            if (not isinstance(title, str) or not title.strip()
                    or len(title) > 200 or not isinstance(description, str)
                    or len(description) > 4000):
                self._json(400, {"error": "A title (up to 200 characters) and description (up to 4000 characters) are required."})
                return
            try:
                task = add_task(title.strip(), description.strip())
            except (OSError, ValueError) as error:
                self._json(400, {"error": str(error)})
                return
            self._json(201, {"task": task})
            return

        self._json(404, {"error": "not found"})


def create_server(host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    """Create a loopback-only server; port 0 picks a free port for tests."""
    if host not in ALLOWED_HOSTS:
        raise ValueError(
            f"ASH only binds to loopback ({', '.join(sorted(ALLOWED_HOSTS))}); got {host!r}"
        )
    return ThreadingHTTPServer((host, port), Handler)
