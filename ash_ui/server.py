"""Zero-dependency, loopback-only HTTP interface for ASH v0.9.

No external packages, no cloud service and no device permissions are required.
The UI is served from ``ash_ui/web/index.html`` with stdlib ``http.server``.
"""
from __future__ import annotations

import json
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

    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        """Keep the terminal clean; the UI does not need request logs."""

    def _send(self, code: int, body, content_type: str):
        data = body.encode("utf-8") if isinstance(body, str) else bytes(body)
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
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
            self._send(200, index_html(), "text/html; charset=utf-8")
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
        elif path == "/api/trace":
            self._json(200, dict(LAST_CONTEXT))
        elif path == "/api/memory":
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
                self._json(200, read_proposal(file))
            except (OSError, ValueError) as error:
                self._json(400, {"error": str(error)})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if self._reject_cross_site():
            return
        if not self._origin_allowed():
            self._json(403, {"reply": "Cross-origin request rejected."})
            return
        content_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if content_type != "application/json":
            self._json(415, {"reply": "Content-Type must be application/json."})
            return
        path = urlparse(self.path).path
        payload = self._read_json()
        if payload is None:
            self._json(400, {"reply": "Invalid request."})
            return

        if path == "/api/chat":
            message = payload.get("message")
            if not isinstance(message, str) or not message.strip():
                self._json(400, {"reply": "Please type a message."})
                return
            message = message.strip()[:MAX_BODY]
            try:
                reply = chat(message)
            except Exception as error:  # noqa: BLE001 - UI must stay usable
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
            if not isinstance(file, str) or decision not in {"approved", "rejected"}:
                self._json(400, {"error": "file and decision (approved/rejected) are required"})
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
