"""ASH Owner Portal P0: read-only operations view over existing payment data.

Scope guardrails (SAGE B1 Option A, P0 only):
- Separate process and loopback port; never served by the user PWA server.
- Owner-token login with server-side sessions; no public registration.
- The payments database is opened ``mode=ro``; this service performs no
  writes to business data (login/logout only mutate in-memory sessions).
- No subscriptions, plans, payouts, or live/test mode controls exist here.
- No secrets are rendered: the database holds no credentials, and nothing
  else is exposed.
"""
from __future__ import annotations

import hmac
import html
import json
import os
import secrets
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}
SESSION_COOKIE = "ash_owner_session"
SESSION_TTL_SECONDS = 8 * 3600
MIN_TOKEN_LENGTH = 16
MAX_BODY = 4096
LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 300
ORDER_STATUSES = ("created", "paid", "failed", "cancelled", "expired")

_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; "
    "form-action 'self'; frame-ancestors 'none'"
)


def _constant_time_equal(supplied: str, expected: str) -> bool:
    if not isinstance(supplied, str) or not isinstance(expected, str):
        return False
    return hmac.compare_digest(
        supplied.encode("utf-8"), expected.encode("utf-8")
    )


def _esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


class OwnerPortalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, owner_token: str, db_path: Path):
        self.owner_token = owner_token
        self.payments_db = Path(db_path)
        self.owner_sessions: dict[str, float] = {}
        # peer address -> (failed attempts, window start) for /login backoff.
        self.login_attempts: dict[str, tuple[int, float]] = {}
        self.owner_lock = threading.Lock()
        super().__init__(address, _Handler)


def create_server(host: str = "127.0.0.1", port: int = 8797, *,
                  owner_token: str | None = None,
                  db_path: Path | None = None) -> OwnerPortalServer:
    token = owner_token if owner_token is not None else os.getenv("ASH_OWNER_TOKEN", "")
    if not isinstance(token, str) or len(token) < MIN_TOKEN_LENGTH:
        raise ValueError(
            "Owner portal requires ASH_OWNER_TOKEN of at least "
            f"{MIN_TOKEN_LENGTH} characters."
        )
    hostname = urlsplit(f"//{host}").hostname or ""
    if hostname not in ALLOWED_HOSTS:
        raise ValueError("Owner portal binds loopback only.")
    if db_path is None:
        from payments.orders import db_path as _default_db_path

        db_path = _default_db_path()
    return OwnerPortalServer((host, int(port)), token, Path(db_path))


def _audit(event: str, outcome: str) -> None:
    try:
        from core.security_audit import record_security_event

        record_security_event(event, outcome)
    except (ImportError, OSError, ValueError):
        pass


class _Handler(BaseHTTPRequestHandler):
    server_version = "ASH-Owner/0.1"

    # -- plumbing ---------------------------------------------------------
    def log_message(self, format, *args):  # stdlib signature
        return

    def _send(self, code: int, body, content_type: str):
        data = body.encode("utf-8") if isinstance(body, str) else bytes(body)
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", _CSP)
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location: str):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _session_token_cookie(self) -> str:
        raw = self.headers.get("Cookie", "")
        for part in raw.split(";"):
            name, _, value = part.strip().partition("=")
            if name == SESSION_COOKIE:
                return value
        return ""

    def _authorized(self) -> bool:
        token = self._session_token_cookie()
        if not token:
            return False
        now = time.time()
        with self.server.owner_lock:
            expiry = self.server.owner_sessions.get(token)
            if expiry is None:
                return False
            if expiry < now:
                self.server.owner_sessions.pop(token, None)
                return False
        return True

    def _require_auth(self, api: bool) -> bool:
        if self._authorized():
            return True
        if api:
            self._send(401, '{"error": "authentication required"}',
                       "application/json; charset=utf-8")
        else:
            self._redirect("/login")
        return False

    def _connect_ro(self):
        target = self.server.payments_db
        uri = f"file:{quote(str(target))}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def _query(self, sql: str, params=(), default=None):
        try:
            with self._connect_ro() as connection:
                return [dict(row) for row in connection.execute(sql, params)]
        except sqlite3.Error:
            return default if default is not None else []

    # -- data -------------------------------------------------------------
    def _summary(self) -> dict:
        by_status = self._query(
            "SELECT status, COUNT(*) AS count, "
            "COALESCE(SUM(amount_minor), 0) AS amount_minor_sum "
            "FROM payment_orders GROUP BY status ORDER BY status"
        )
        paid_totals = self._query(
            "SELECT currency, COALESCE(SUM(amount_minor), 0) AS amount_minor_sum "
            "FROM payment_orders WHERE status = 'paid' GROUP BY currency"
        )
        recent_orders = self._query(
            "SELECT order_id, provider, amount_minor, currency, status, "
            "created_at FROM payment_orders ORDER BY rowid DESC LIMIT 10"
        )
        recent_events = self._query(
            "SELECT event_id, provider, event_type, amount_minor, currency, "
            "status, received_at FROM payment_events ORDER BY rowid DESC LIMIT 10"
        )
        return {
            "orders_by_status": by_status,
            "paid_totals": paid_totals,
            "recent_orders": recent_orders,
            "recent_events": recent_events,
        }

    def _orders(self, status: str, limit: int):
        if status:
            return self._query(
                "SELECT order_id, provider, amount_minor, currency, status, "
                "payment_id, created_at, updated_at FROM payment_orders "
                "WHERE status = ? ORDER BY rowid DESC LIMIT ?",
                (status, limit),
            )
        return self._query(
            "SELECT order_id, provider, amount_minor, currency, status, "
            "payment_id, created_at, updated_at FROM payment_orders "
            "ORDER BY rowid DESC LIMIT ?",
            (limit,),
        )

    def _events(self, limit: int):
        return self._query(
            "SELECT event_id, provider, event_type, amount_minor, currency, "
            "status, order_id, payment_id, received_at FROM payment_events "
            "ORDER BY rowid DESC LIMIT ?",
            (limit,),
        )

    # -- rendering ----------------------------------------------------------
    def _page(self, title: str, body: str) -> str:
        return (
            "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>{_esc(title)} · ASH Owner Portal</title>"
            "<style>body{font-family:system-ui,sans-serif;background:#03050d;"
            "color:#edf3ff;margin:24px}table{border-collapse:collapse;margin:12px 0}"
            "th,td{border:1px solid rgba(140,194,255,.35);padding:6px 10px;text-align:left}"
            "a{color:#67f0ff}input,select,button{min-height:40px;padding:6px 10px}"
            ".note{color:#9fb1d2;font-size:13px}</style></head><body>"
            "<nav><a href=\"/\">Dashboard</a> · <a href=\"/orders\">Orders</a> · "
            "<a href=\"/events\">Events</a> · "
            "<form method=\"post\" action=\"/logout\" style=\"display:inline\">"
            "<button type=\"submit\">Log out</button></form></nav>"
            f"{body}</body></html>"
        )

    def _table(self, columns, rows) -> str:
        head = "".join(f"<th>{_esc(label)}</th>" for label in columns)
        body_rows = "".join(
            "<tr>" + "".join(
                f"<td>{_esc(row.get(key, ''))}</td>" for key in columns
            ) + "</tr>"
            for row in rows
        ) or "<tr><td colspan=\"99\">No records.</td></tr>"
        return f"<table><tr>{head}</tr>{body_rows}</table>"

    # -- routes -------------------------------------------------------------
    def do_GET(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/login":
            error = ""
            if query.get("error", [""])[0] == "1":
                error = "<p>Invalid owner token.</p>"
            self._send(200, (
                "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
                "<title>Owner sign in · ASH Owner Portal</title>"
                "<style>body{font-family:system-ui,sans-serif;background:#03050d;"
                "color:#edf3ff;margin:24px}input{min-height:44px;padding:8px 10px}"
                "button{min-height:44px;padding:8px 16px}</style></head><body>"
                "<h1>ASH Owner Portal</h1>"
                "<p>Read-only operations view (P0). Authorized owner only.</p>"
                f"{error}"
                "<form method=\"post\" action=\"/login\">"
                "<label>Owner token <input type=\"password\" name=\"token\" "
                "autocomplete=\"current-password\" required></label> "
                "<button type=\"submit\">Sign in</button></form>"
                "</body></html>"
            ), "text/html; charset=utf-8")
            return

        if path.startswith("/api/"):
            if not self._require_auth(api=True):
                return
            if path == "/api/summary":
                self._send(200, json.dumps(self._summary()),
                           "application/json; charset=utf-8")
            else:
                self._send(404, '{"error": "not found"}',
                           "application/json; charset=utf-8")
            return

        if not self._require_auth(api=False):
            return

        if path == "/":
            summary = self._summary()
            body = (
                "<h1>Owner Portal — read-only (P0)</h1>"
                "<p class=\"note\">One-time payment records only. No "
                "subscriptions, payouts, or live-mode controls exist in P0.</p>"
                "<h2>Orders by status</h2>"
                + self._table(["status", "count", "amount_minor_sum"],
                              summary["orders_by_status"])
                + "<h2>Paid totals (minor units)</h2>"
                + self._table(["currency", "amount_minor_sum"],
                              summary["paid_totals"])
                + "<h2>Recent orders</h2>"
                + self._table(
                    ["order_id", "provider", "amount_minor", "currency",
                     "status", "created_at"],
                    summary["recent_orders"],
                )
                + "<p><a href=\"/orders\">All orders</a> · "
                  "<a href=\"/events\">Ledger events</a></p>"
            )
            self._send(200, self._page("Dashboard", body),
                       "text/html; charset=utf-8")
            return

        if path == "/orders":
            status = query.get("status", [""])[0]
            if status and status not in ORDER_STATUSES:
                status = ""
            try:
                limit = int(query.get("limit", ["50"])[0])
            except ValueError:
                limit = 50
            limit = max(1, min(200, limit))
            options = "".join(
                f"<option value=\"{_esc(s)}\""
                f"{' selected' if s == status else ''}>{_esc(s or 'all')}</option>"
                for s in ("",) + ORDER_STATUSES
            )
            body = (
                "<h1>Orders</h1>"
                "<form method=\"get\" action=\"/orders\"><label>Status "
                f"<select name=\"status\">{options}</select></label> "
                "<button type=\"submit\">Filter</button></form>"
                + self._table(
                    ["order_id", "provider", "amount_minor", "currency",
                     "status", "payment_id", "created_at", "updated_at"],
                    self._orders(status, limit),
                )
            )
            self._send(200, self._page("Orders", body),
                       "text/html; charset=utf-8")
            return

        if path == "/events":
            body = "<h1>Ledger events</h1>" + self._table(
                ["event_id", "provider", "event_type", "amount_minor",
                 "currency", "status", "order_id", "payment_id", "received_at"],
                self._events(50),
            )
            self._send(200, self._page("Events", body),
                       "text/html; charset=utf-8")
            return

        self._send(404, self._page("Not found", "<h1>Not found</h1>"),
                   "text/html; charset=utf-8")

    def _read_form(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length < 0 or length > MAX_BODY:
            return {}
        raw = self.rfile.read(length) if length else b""
        try:
            parsed = parse_qs(raw.decode("utf-8"))
        except UnicodeDecodeError:
            return {}
        return {key: values[0] for key, values in parsed.items() if values}

    def _origin_allowed(self) -> bool:
        """Reject cross-site form posts while still allowing a documented tunnel.

        The Host allowlist is not enforced here because the portal is documented
        for owner-managed tunnels; instead the Origin (when present) must match
        the Host actually used for the request.
        """
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        try:
            parsed_origin = urlsplit(origin)
            parsed_host = urlsplit("//" + self.headers.get("Host", ""))
            origin_port = parsed_origin.port
            host_port = parsed_host.port
        except ValueError:
            return False
        if parsed_origin.scheme not in {"http", "https"}:
            return False
        if parsed_origin.hostname != parsed_host.hostname:
            return False
        if origin_port is not None and host_port is not None:
            return origin_port == host_port
        # Behind an HTTPS tunnel the browser origin is https://host (implicit
        # 443) while the Host header usually carries no port.
        return (
            parsed_origin.scheme == "https"
            and origin_port in (None, 443)
            and host_port in (None, 443)
        )

    def do_POST(self):
        path = urlsplit(self.path).path
        if not self._origin_allowed():
            self._send(403, self._page("Forbidden", "<h1>Forbidden</h1>"),
                       "text/html; charset=utf-8")
            return
        if path == "/login":
            form = self._read_form()
            supplied = form.get("token", "")
            peer = self.client_address[0] if self.client_address else "unknown"
            now = time.time()
            with self.server.owner_lock:
                count, window = self.server.login_attempts.get(peer, (0, now))
                if now - window > LOGIN_WINDOW_SECONDS:
                    count, window = 0, now
                wait = max(1, int(LOGIN_WINDOW_SECONDS - (now - window)))
                limited = count >= LOGIN_MAX_ATTEMPTS
            if limited:
                _audit("owner.portal.login", "rate-limited")
                self._send(
                    429,
                    self._page("Too many attempts",
                               f"<h1>Too many attempts</h1><p>Try again in {wait} seconds.</p>"),
                    "text/html; charset=utf-8",
                )
                return
            if not _constant_time_equal(supplied, self.server.owner_token):
                with self.server.owner_lock:
                    self.server.login_attempts[peer] = (count + 1, window)
                _audit("owner.portal.login", "denied")
                self._redirect("/login?error=1")
                return
            token = secrets.token_urlsafe(32)
            with self.server.owner_lock:
                self.server.login_attempts.pop(peer, None)
                self.server.owner_sessions[token] = time.time() + SESSION_TTL_SECONDS
            _audit("owner.portal.login", "success")
            secure = "; Secure" if os.getenv("ASH_OWNER_SECURE_COOKIE") == "1" else ""
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header(
                "Set-Cookie",
                f"{SESSION_COOKIE}={token}; HttpOnly; Path=/; "
                f"SameSite=Strict{secure}",
            )
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        if path == "/logout":
            if not self._authorized():
                self._redirect("/login")
                return
            with self.server.owner_lock:
                self.server.owner_sessions.pop(self._session_token_cookie(), None)
            _audit("owner.portal.logout", "success")
            self.send_response(302)
            self.send_header("Location", "/login")
            self.send_header(
                "Set-Cookie",
                f"{SESSION_COOKIE}=; HttpOnly; Path=/; SameSite=Strict; Max-Age=0",
            )
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        self.send_response(405)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _method_not_allowed(self):
        self.send_response(405)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_PUT = _method_not_allowed
    do_DELETE = _method_not_allowed
    do_PATCH = _method_not_allowed


def main() -> None:
    try:
        port = int(os.getenv("ASH_OWNER_PORT", "8797"))
    except ValueError:
        port = 8797
    server = create_server("127.0.0.1", port)
    print(f"ASH Owner Portal (local, read-only) -> http://127.0.0.1:{port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
