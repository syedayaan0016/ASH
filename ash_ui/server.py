"""Zero-dependency, loopback-only HTTP interface for ASH v0.9.

No external packages, no cloud service and no device permissions are required.
The UI is served from the repo-root ``frontend/`` directory with stdlib
``http.server`` (``ash_ui/web`` remains a fallback for older installs).
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse, urlsplit

import dev
from automation.approval import decide_proposal, read_proposal, review_proposals
from automation.task_manager import add_task
from core import __version__
from core.assistant import (
    LAST_CONTEXT, chat, clear_conversation_history, handle_memory_command,
    load_memory as load_conversation_history,
)
from core.memory import list_memories, load_profile

_LEGACY_WEB_DIR = Path(__file__).resolve().parent / "web"
_REPO_FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
WEB_DIR = _REPO_FRONTEND_DIR if _REPO_FRONTEND_DIR.is_dir() else _LEGACY_WEB_DIR
# Whitelisted static assets: path -> media type. Anything else is not served.
STATIC_TEXT = {
    "/js/theme-init.js": "application/javascript; charset=utf-8",
    "/js/api.js": "application/javascript; charset=utf-8",
    "/js/chat.js": "application/javascript; charset=utf-8",
    "/js/app.js": "application/javascript; charset=utf-8",
    "/css/theme.css": "text/css; charset=utf-8",
    "/css/glass.css": "text/css; charset=utf-8",
    "/css/responsive.css": "text/css; charset=utf-8",
    "/css/components.css": "text/css; charset=utf-8",
    "/manifest.json": "application/manifest+json; charset=utf-8",
    "/sw.js": "application/javascript; charset=utf-8",
}
STATIC_BYTES = {
    "/assets/icons/icon-192.png": "image/png",
    "/assets/icons/icon-512.png": "image/png",
    "/assets/logo.svg": "image/svg+xml",
}
MAX_BODY = 16_000
SERVER_CONTROL_HEADER = "X-ASH-Server-Control"
SERVER_CONTROL_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_IMAGE_CALLS = {}
_IMAGE_LOCK = threading.Lock()
IMAGE_RATE_LIMIT = 2
IMAGE_RATE_WINDOW = 60
IMAGE_URL_TTL_SECONDS = 6 * 3600
PAYMENT_ACTION_PATHS = {"/api/payments/verify", "/api/payments/cancel", "/api/payments/retry"}
# Loopback names only: a rebound DNS name must never reach this server.
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; manifest-src 'self'; "
    "worker-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


def constant_time_equal(supplied: str, expected: str) -> bool:
    """Compare two strings in constant time; non-ASCII input must not raise."""
    if not isinstance(supplied, str) or not isinstance(expected, str):
        return False
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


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


def checkout_html(order: dict, nonce: str = "", pay_token: str = "") -> str:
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
const payToken = __PAY_TOKEN__;
document.getElementById('amount').textContent =
  (order.amount_minor / 100).toFixed(2) + ' ' + order.currency;
const status = document.getElementById('status');
function showRetry(message) {
  const button = document.createElement('button');
  button.type = 'button'; button.id = 'retry'; button.textContent = 'Retry';
  status.replaceChildren(document.createTextNode(message + ' '), button);
}
function fail(message) { showRetry(message); wireRetry(); }
function wireRetry() {
  const button = document.getElementById('retry');
  if (!button) return;
  button.addEventListener('click', async () => {
    status.textContent = 'Preparing a new order…';
    try {
      const res = await fetch('/api/payments/retry', {
        method: 'POST', headers: {'Content-Type': 'application/json', 'X-ASH-Token': payToken},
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
            method: 'POST', headers: {'Content-Type': 'application/json', 'X-ASH-Token': payToken},
            body: JSON.stringify({order_id: order.order_id})
          });
        } catch (error) { /* The order stays attemptable; retry is still possible. */ }
        showRetry('Checkout closed.');
        wireRetry();
      }
    },
    handler: async (response) => {
      status.textContent = 'Verifying payment…';
      try {
        const res = await fetch('/api/payments/verify', {
          method: 'POST', headers: {'Content-Type': 'application/json', 'X-ASH-Token': payToken},
          body: JSON.stringify({
            order_id: order.order_id,
            razorpay_payment_id: response.razorpay_payment_id,
            razorpay_signature: response.razorpay_signature
          })
        });
        const data = await res.json();
        if (res.ok) status.textContent = 'Payment verified. Thank you!';
        else { showRetry(data.error || 'Verification failed.'); wireRetry(); }
      } catch (error) { fail('Verification unavailable.'); }
    }
  });
  document.getElementById('pay').addEventListener('click', () => rzp.open());
  document.getElementById('pay').click();
}
</script></body></html>
""".replace("__ORDER__", safe).replace("__NONCE__", nonce).replace(
    "__PAY_TOKEN__", json.dumps(pay_token)
)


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
        "state_error": "Local runtime state is unavailable." if state_error else None,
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
        self.send_header("Permissions-Policy", "camera=(), geolocation=(), microphone=(self)")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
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

    def _server_control_authorized(self) -> bool:
        """Authenticate a private daemon control call from this loopback socket."""
        expected = getattr(self.server, "ash_control_token", None)
        supplied = self.headers.get(SERVER_CONTROL_HEADER, "")
        if (not expected or not SERVER_CONTROL_TOKEN_RE.fullmatch(supplied)
                or not constant_time_equal(supplied, expected)):
            return False
        try:
            peer = ipaddress.ip_address(self.client_address[0])
            bound = ipaddress.ip_address(self.server.server_address[0])
            host = urlsplit("//" + self.headers.get("Host", ""))
        except (ValueError, IndexError, TypeError):
            return False
        if isinstance(peer, ipaddress.IPv6Address) and peer.ipv4_mapped:
            peer = peer.ipv4_mapped
        if not peer.is_loopback or not bound.is_loopback:
            return False
        if (host.username is not None or host.password is not None or host.path
                or host.query or host.fragment):
            return False
        allowed_hosts = {bound.compressed}
        if bound.is_loopback:
            allowed_hosts.add("localhost")
        port = host.port or 80
        return (
            (host.hostname or "").lower() in allowed_hosts
            and port == self.server.server_port
        )

    def _reject_cross_site(self) -> bool:
        """Reject rebinding hosts and explicit origins outside this loopback app."""
        if not self._host_allowed():
            self._json(403, {"error": "forbidden host"})
            return True
        if not self._origin_allowed():
            self._json(403, {"error": "cross-origin request rejected"})
            return True
        return False

    def _json(self, code: int, payload: dict):
        self._send(code, json.dumps(payload), "application/json; charset=utf-8")

    def _session_authorized(self) -> bool:
        expected = getattr(self.server, "ash_session_token", "")
        supplied = self.headers.get("X-ASH-Token", "")
        return bool(expected and constant_time_equal(supplied, expected))

    def _pay_capability(self, order_id) -> str:
        """Order-scoped checkout capability; never reveals the session token."""
        if not isinstance(order_id, str) or not order_id:
            return ""
        return hmac.new(
            self.server.ash_session_token.encode("utf-8"),
            f"pay:{order_id}".encode("utf-8"), hashlib.sha256,
        ).hexdigest()

    def _pay_url(self, url, order_id) -> str:
        if not isinstance(url, str) or not url.startswith("/") or "token=" in url:
            return url
        capability = self._pay_capability(order_id)
        if not capability:
            return url
        separator = "&" if "?" in url else "?"
        return f"{url}{separator}token={capability}"

    def _payment_action_authorized(self, order_id) -> bool:
        if self._session_authorized():
            return True
        supplied = self.headers.get("X-ASH-Token", "")
        capability = self._pay_capability(order_id)
        return bool(capability and constant_time_equal(supplied, capability))

    def _generated_url(self, filename: str) -> str:
        expires = int(time.time()) + IMAGE_URL_TTL_SECONDS
        signature = hmac.new(
            self.server.ash_session_token.encode("utf-8"),
            f"{filename}:{expires}".encode("utf-8"), hashlib.sha256,
        ).hexdigest()
        return f"/generated/{quote(filename, safe='')}?sig={signature}&exp={expires}"

    def _take_api_limit(self, path: str) -> bool:
        limits = {
            "/api/chat": (12, 60),
            "/api/images/generate": (IMAGE_RATE_LIMIT, IMAGE_RATE_WINDOW),
            "/api/payments/order": (5, 60),
            "/api/payments/retry": (5, 60),
            "/api/tasks": (30, 60),
            "/api/memory": (30, 60),
        }
        limit, window = limits.get(path, (180, 60))
        now = time.monotonic()
        peer = self.client_address[0] if self.client_address else "unknown"
        with self.server.ash_rate_lock:
            key = (peer, path)
            recent = [stamp for stamp in self.server.ash_rate_calls.get(key, ())
                      if now - stamp < window]
            if len(recent) >= limit:
                self.server.ash_rate_calls[key] = recent
                return False
            recent.append(now)
            self.server.ash_rate_calls[key] = recent
            if len(self.server.ash_rate_calls) > 512:
                self.server.ash_rate_calls = {
                    entry: kept for entry, stamps in self.server.ash_rate_calls.items()
                    if (kept := [stamp for stamp in stamps if now - stamp < 60])
                }
        return True

    def _audit(self, event: str, outcome: str = "success") -> None:
        try:
            from core.security_audit import record_security_event
            record_security_event(event, outcome)
        except (OSError, ValueError):
            logging.getLogger("ash.security").error(
                "Could not persist security event: %s", event
            )

    def _collection(self, key: str, loader, empty):
        """Answer with live backend data, or an empty list plus a warning."""
        try:
            self._json(200, {key: loader()})
        except (OSError, ValueError):
            self._json(200, {key: empty, "warning": "Local state is unavailable."})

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
        if path.startswith("/api/") and path != "/api/server/health":
            if not self._session_authorized():
                self._json(401, {"error": "Missing or invalid session token."})
                return
            if not self._take_api_limit(path):
                self._json(429, {"error": "Request rate limit reached; try again shortly."})
                return
        if path in ("/", "/index.html"):
            try:
                html = index_html()
            except OSError:
                self._json(503, {"error": "Frontend shell is unavailable."})
                return
            self._send(200, html.replace("__ASH_TOKEN__", self.server.ash_session_token),
                       "text/html; charset=utf-8")
        elif path in STATIC_TEXT or path == "/manifest.webmanifest":
            # /manifest.webmanifest stays a read-only alias for older installs.
            target = "/manifest.json" if path == "/manifest.webmanifest" else path
            try:
                body = (WEB_DIR / target.lstrip("/")).read_text(encoding="utf-8")
            except OSError:
                self._json(404, {"error": "Static asset not found."})
                return
            self._send(200, body, STATIC_TEXT[target])
        elif path in STATIC_BYTES:
            try:
                body = (WEB_DIR / path.lstrip("/")).read_bytes()
            except OSError:
                self._json(404, {"error": "Static asset not found."})
                return
            self._send(200, body, STATIC_BYTES[path])
        elif path == "/api/server/health":
            if not self._server_control_authorized():
                self._json(401, {"error": "Missing or invalid server control token."})
                return
            instance_id = getattr(self.server, "ash_instance_id", None)
            if not instance_id:
                self._json(404, {"error": "Daemon control is not enabled."})
                return
            with self.server.ash_shutdown_lock:
                state = self.server.ash_state
            self._json(200, {"instance_id": instance_id, "state": state})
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
            except Exception:
                # Do not leak internal config/path details to the browser.
                self._json(200, {"provider": "unavailable", "error": "Payment configuration unavailable."})
        elif path == "/api/capabilities":
            from providers.capabilities import all_capabilities
            self._json(200, all_capabilities())
        elif path == "/api/personality":
            from core.personality import public_profile
            self._json(200, public_profile())
        elif path == "/api/about":
            self._json(200, {
                "name": "ASH",
                "version": __version__,
                "release": "Liquid Glass Beta",
                "developer": "ASH Project (open-source project; see repository for maintainers)",
                "contact": "Set by the operator/deployer. No contact email is bundled in this build.",
                "license": "See LICENSE in the repository.",
                "local_first": True,
                "data_storage": "Local device memory directory (operator-managed)",
                "notes": [
                    "ASH runs locally on this device. The interface is served on loopback only.",
                    "Memory is stored locally in the memory/ directory on this device.",
                    "Chat/provider requests may be sent to the AI provider you configure; local providers keep data on-device.",
                    "No analytics or tracking cookies are built into this local interface.",
                    "Payments are optional and, when configured, are handled by the selected payment provider.",
                ],
            })
        elif path == "/api/memory/export":
            from core.memory import export_profile
            try:
                payload = export_profile()
            except Exception:
                self._json(503, {"error": "Memory export unavailable."})
                return
            data = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="ash-memory-export.json"')
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
            self.end_headers()
            self.wfile.write(data)
        elif path == "/api/images/history":
            from providers.image_history import ImageHistoryError, list_images
            try:
                raw_limit = parse_qs(urlsplit(self.path).query).get("limit", ["50"])[0]
                images = list_images(limit=raw_limit)
                for item in images:
                    item["url"] = self._generated_url(item["filename"])
                self._json(200, {"images": images})
            except ValueError as error:
                self._json(400, {"error": str(error)[:200]})
            except (ImageHistoryError, OSError):
                self._json(503, {"error": "Local image history is unavailable."})
        elif path.startswith("/generated/"):
            name = path.rsplit("/", 1)[-1]
            if not name or "/" in name or ".." in name or not name.endswith((".png", ".jpg", ".jpeg")):
                self._json(400, {"error": "invalid image name"})
                return
            query = parse_qs(urlsplit(self.path).query)
            supplied = query.get("sig", [""])[0]
            expires_raw = query.get("exp", [""])[0]
            if not expires_raw.isascii() or not expires_raw.isdigit():
                self._json(401, {"error": "Missing or invalid image access token."})
                return
            if int(expires_raw) < int(time.time()):
                self._json(401, {"error": "Image access token expired; reload image history."})
                return
            expected = hmac.new(
                self.server.ash_session_token.encode("utf-8"),
                f"{name}:{expires_raw}".encode("utf-8"), hashlib.sha256,
            ).hexdigest()
            if not constant_time_equal(supplied, expected):
                self._json(401, {"error": "Missing or invalid image access token."})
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
            supplied = (
                parse_qs(urlsplit(self.path).query).get("token", [""])[0]
                or self.headers.get("X-ASH-Token", "")
            )
            order_id = parse_qs(urlsplit(self.path).query).get("order", [""])[0]
            if not (constant_time_equal(supplied, self.server.ash_session_token)
                    or constant_time_equal(supplied, self._pay_capability(order_id))):
                self._json(401, {"error": "Missing or invalid session token."})
                return
            from payments.orders import get_order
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
                self._send(200, checkout_html(
                    checkout, nonce, self._pay_capability(order["order_id"])),
                           "text/html; charset=utf-8", csp=checkout_csp(nonce))
        elif path == "/api/trace":
            self._json(200, dict(LAST_CONTEXT))
        elif path == "/api/infra/status":
            # Read-only administrator view: no secrets, no mutation methods.
            from providers.llm import (
                local_max_ram_mb,
                local_preferred_model,
                local_resource_snapshot,
                provider_status,
            )
            from providers.quota import get_quota_manager

            try:
                provider_st = provider_status()
            except Exception:  # noqa: BLE001 - diagnostics must not fail
                provider_st = {}
            try:
                quota_snap = get_quota_manager().snapshot()
            except Exception:  # noqa: BLE001
                quota_snap = {"day": None, "providers": {}}
            try:
                resource = local_resource_snapshot()
            except Exception:  # noqa: BLE001
                resource = {}

            local_available = any(
                st.get("privacy") == "local" and st.get("available")
                for st in provider_st.values()
            )
            self._json(200, {
                "zero_paid_mode": os.getenv("ASH_ZERO_PAID_MODE", "") == "1",
                "offline_capable": bool(local_available),
                "local_max_ram_mb": local_max_ram_mb(),
                "local_preferred_model": local_preferred_model(),
                "resource": resource,
                "providers": provider_st,
                "quota": quota_snap,
            })
        elif path == "/api/conversation/export":
            try:
                self._json(200, {"messages": load_conversation_history()})
            except OSError:
                self._json(503, {"error": "Conversation export unavailable."})
        elif path == "/api/memory":
            try:
                self._json(200, {
                    "items": list_memories(),
                    "enabled": bool(load_profile().get("enabled", False)),
                })
            except ValueError as error:
                self._json(200, {"items": [], "warning": str(error)[:200]})
            except OSError:
                self._json(200, {"items": [], "warning": "Memory is unavailable."})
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
                    (self.server.ash_session_token + content["file"]).encode()
                ).hexdigest()[:32]
                self._json(200, content)
            except ValueError as error:
                self._json(400, {"error": str(error)[:300]})
            except OSError:
                self._json(404, {"error": "Proposal not available."})
        else:
            self._json(404, {"error": "not found"})

    def _method_not_allowed(self):
        self._send(405, json.dumps({"error": "method not allowed"}),
                   "application/json; charset=utf-8")

    def do_PUT(self):
        self._method_not_allowed()

    def do_DELETE(self):
        self._method_not_allowed()

    def do_PATCH(self):
        self._method_not_allowed()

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
        if path == "/api/server/shutdown":
            payload = self._read_json()
            if payload is None:
                self._json(400, {"error": "Invalid shutdown request."})
                return
            if not self._server_control_authorized():
                self._json(401, {"error": "Missing or invalid server control token."})
                return
            instance_id = getattr(self.server, "ash_instance_id", None)
            if not instance_id or payload.get("instance_id") != instance_id:
                self._json(409, {"error": "Daemon instance does not match."})
                return
            with self.server.ash_shutdown_lock:
                schedule_shutdown = not self.server.ash_shutdown_scheduled
                self.server.ash_shutdown_scheduled = True
                self.server.ash_state = "stopping"
            self._json(202, {"instance_id": instance_id, "state": "stopping"})
            if schedule_shutdown:
                threading.Thread(
                    target=self.server.shutdown, daemon=True,
                ).start()
            return

        if path not in PAYMENT_ACTION_PATHS and not self._session_authorized():
            self._json(401, {"error": "Missing or invalid session token."})
            return
        if not self._take_api_limit(path):
            self._json(429, {"error": "Request rate limit reached; try again shortly."})
            return
        payload = self._read_json()
        if payload is None:
            self._json(400, {"reply": "Invalid request."})
            return
        if path in PAYMENT_ACTION_PATHS:
            order_id_value = payload.get("order_id")
            if not self._payment_action_authorized(
                    order_id_value if isinstance(order_id_value, str) else ""):
                self._json(401, {"error": "Missing or invalid session token."})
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
                self._audit("payment.order_created")
                self._json(200, {
                    "provider": "razorpay",
                    "order_id": session["order_id"],
                    "url": self._pay_url(session["url"], session["order_id"]),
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
                if payment.get("order_id") != order["order_id"]:
                    self._json(400, {"error": "Payment does not match the order."})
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
                self._audit("payment.verified")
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

        if path == "/api/images/history/delete":
            from providers.image_history import ImageHistoryError, delete_image
            from providers.images import OUTPUT_DIR
            if payload.get("confirm") is not True:
                self._json(400, {
                    "error": "Explicit image deletion confirmation is required."
                })
                return
            try:
                deleted = delete_image(
                    payload.get("image_id"), output_dir=OUTPUT_DIR,
                )
            except (ImageHistoryError, OSError):
                self._json(503, {"error": "Local image history is unavailable."})
                return
            except (TypeError, ValueError) as error:
                self._json(400, {"error": str(error)[:200]})
                return
            if not deleted:
                self._json(404, {"error": "Image history entry was not found."})
                return
            self._audit("image.deleted")
            self._json(200, {"deleted": True})
            return

        if path == "/api/images/generate":
            from providers.images import ImageError, generate_image
            now = time.monotonic()
            with _IMAGE_LOCK:
                recent = [
                    stamp for stamp in _IMAGE_CALLS.get(self.server.ash_session_token, [])
                    if now - stamp < IMAGE_RATE_WINDOW
                ]
                if len(recent) >= IMAGE_RATE_LIMIT:
                    self._json(429, {"error": "Image rate limit reached; try again shortly."})
                    return
                recent.append(now)
                _IMAGE_CALLS[self.server.ash_session_token] = recent
            if payload.get("confirm") is not True:
                self._json(400, {
                    "error": "Explicit image-generation confirmation is required."
                })
                return
            prompt = payload.get("prompt")
            size = payload.get("size", "1024x1024")
            provider = payload.get("provider")
            try:
                result = generate_image(prompt, size=size, provider=provider)
            except (ImageError, ValueError) as error:
                self._json(400, {"error": str(error)[:300]})
                return
            filename = Path(result.get("path", "")).name
            result["url"] = self._generated_url(filename)
            self._audit("image.generated")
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
            self._audit("payment.order_cancelled")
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
            self._audit("payment.order_retried")
            self._json(200, {
                "order_id": session["order_id"],
                "url": self._pay_url(session["url"], session["order_id"]),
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

        if path == "/api/conversation/clear":
            if payload.get("confirm") is not True:
                self._json(400, {"error": "Explicit conversation deletion confirmation is required."})
                return
            try:
                clear_conversation_history()
            except OSError:
                self._json(503, {"error": "Conversation history could not be cleared."})
                return
            self._audit("conversation.cleared")
            self._json(200, {"cleared": True})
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
            except ValueError as error:
                reply = f"Memory error: {str(error)[:200]}"
                items = []
            except OSError:
                reply = "Memory is unavailable right now."
                items = []
            if command.split(maxsplit=1)[0].lower() in {
                "delete", "update", "promote", "off", "on", "add", "import",
            }:
                self._audit("memory.command")
            self._json(200, {"reply": reply, "items": items})
            return

        if path == "/api/proposals/decide":
            file = payload.get("file")
            decision = payload.get("decision")
            review_token = payload.get("review_token")
            expected = hashlib.sha256(
                (self.server.ash_session_token + str(file)).encode()
            ).hexdigest()[:32]
            if (not isinstance(file, str) or decision not in {"approved", "rejected"}
                    or not constant_time_equal(str(review_token or ""), expected)):
                self._json(400, {"error": "file, decision and a matching review_token are required"})
                return
            try:
                record = decide_proposal(file, decision)
            except ValueError as error:
                self._json(400, {"error": str(error)[:300]})
                return
            except OSError:
                self._json(503, {"error": "Proposal update unavailable."})
                return
            self._audit("proposal.decision")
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
            except ValueError as error:
                self._json(400, {"error": str(error)[:300]})
                return
            except OSError:
                self._json(503, {"error": "Task storage unavailable."})
                return
            self._audit("task.created")
            self._json(201, {"task": task})
            return

        self._json(404, {"error": "not found"})


class _IPv6ThreadingHTTPServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6


class _BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """Bound request threads so bursts cannot create unbounded workers."""
    request_queue_size = 16
    daemon_threads = True

    def __init__(self, address, handler):
        self._request_slots = threading.BoundedSemaphore(32)
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        if not self._request_slots.acquire(blocking=False):
            try:
                request.sendall(
                    b"HTTP/1.1 503 Service Unavailable\r\n"
                    b"Connection: close\r\nContent-Length: 0\r\n\r\n"
                )
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._request_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._request_slots.release()


class _IPv6BoundedThreadingHTTPServer(_BoundedThreadingHTTPServer):
    address_family = socket.AF_INET6


def create_server(host: str = "127.0.0.1", port: int = 0, *,
                  instance_id: str | None = None,
                  control_token: str | None = None) -> ThreadingHTTPServer:
    """Create a loopback-only server; port 0 picks a free port for tests."""
    if host not in ALLOWED_HOSTS:
        raise ValueError(
            f"ASH only binds to loopback ({', '.join(sorted(ALLOWED_HOSTS))}); got {host!r}"
        )
    if bool(instance_id) != bool(control_token):
        raise ValueError("Daemon instance and control token must be supplied together.")
    if instance_id and not re.fullmatch(r"[0-9a-f]{32}", instance_id):
        raise ValueError("Invalid daemon instance id.")
    if control_token and not SERVER_CONTROL_TOKEN_RE.fullmatch(control_token):
        raise ValueError("Invalid daemon control token.")
    server_type = (
        _IPv6BoundedThreadingHTTPServer if host == "::1"
        else _BoundedThreadingHTTPServer
    )
    server = server_type((host, port), Handler)
    server.ash_instance_id = instance_id
    server.ash_control_token = control_token
    server.ash_session_token = secrets.token_urlsafe(32)
    server.ash_rate_lock = threading.Lock()
    server.ash_rate_calls = {}
    server.ash_shutdown_lock = threading.Lock()
    server.ash_shutdown_scheduled = False
    server.ash_state = "running"
    return server
