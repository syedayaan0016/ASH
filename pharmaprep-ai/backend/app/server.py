"""On-device stdlib HTTP server backed by SQLite."""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from . import api, config as cfg
from .db import init_db, transaction
from .security import hash_password, iso


def bootstrap_super_admin() -> None:
    """Deployment-time bootstrap only. No email-based privilege escalation exists."""
    email = os.environ.get("PP_SUPER_ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("PP_SUPER_ADMIN_PASSWORD", "")
    if not email or not password:
        print("[bootstrap] PP_SUPER_ADMIN_EMAIL/PP_SUPER_ADMIN_PASSWORD not set — no super admin created.",
              file=sys.stderr)
        return
    with transaction() as conn:
        if conn.execute("SELECT 1 FROM users WHERE role='super_admin'").fetchone():
            return
        if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            print("[bootstrap] bootstrap email already belongs to another account — skipping.", file=sys.stderr)
            return
        conn.execute(
            """INSERT INTO users(id,email,password_hash,full_name,student_id,role,created_at)
               VALUES (?,?,?,'Platform Owner','OWNER','super_admin',?)""",
            ("usr_" + secrets.token_hex(10), email, hash_password(password), iso()),
        )
        print("[bootstrap] Super Admin account created from deployment secrets.", file=sys.stderr)


class Handler(BaseHTTPRequestHandler):
    server_version = "PharmaPrep/1.0"

    def log_message(self, fmt: str, *args) -> None:  # keep logs readable
        if os.environ.get("PP_VERBOSE"):
            super().log_message(fmt, *args)

    def _cors(self) -> None:
        origin = self.headers.get("Origin", "")
        configured = os.environ.get("PP_CORS_ORIGIN", "http://127.0.0.1:3000,http://localhost:3000")
        allowed = {item.strip() for item in configured.split(",") if item.strip()}
        if origin and origin in allowed:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Razorpay-Signature")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Max-Age", "86400")

    def _dispatch(self) -> None:
        parsed = urlparse(self.path)
        if self.command == "OPTIONS":
            self.send_response(204)
            self._cors()
            self.end_headers()
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = -1
        max_body = (cfg.settings.max_upload_mb * 1024 * 1024 * 4 // 3) + 65536
        if length < 0 or length > max_body:
            payload = json.dumps({"error": "request body is too large or invalid", "code": "body_limit"}).encode()
            self.send_response(413 if length >= 0 else 400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self._cors()
            self.end_headers()
            self.wfile.write(payload)
            self.close_connection = True
            return
        body = self.rfile.read(length) if length else b""
        response = api.handle(self.command, parsed.path, dict(self.headers), body, parsed.query)
        payload = response.raw if response.raw is not None else json.dumps(
            response.data, ensure_ascii=False
        ).encode("utf-8")
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        for key, value in response.headers.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    do_GET = _dispatch
    do_POST = _dispatch
    do_PATCH = _dispatch
    do_PUT = _dispatch
    do_DELETE = _dispatch
    do_OPTIONS = _dispatch
    do_HEAD = _dispatch


def main() -> None:
    init_db()
    bootstrap_super_admin()
    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("PP_HOST", "127.0.0.1")
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"PharmaPrep AI API listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
