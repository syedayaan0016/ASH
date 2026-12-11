"""HTTP-agnostic request router. The stdlib server adapts to/from these objects.

The same handlers can be mounted on FastAPI later without changing business logic.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import sys
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable
from urllib.parse import parse_qs

from . import config as cfg
from .db import config_map, session, transaction
from .security import (
    create_session, hash_password, iso, parse_iso, require_role, revoke_all_sessions,
    revoke_session, user_from_token, utcnow, valid_email, verify_password,
)
from .services import audit, documents, payments, subscriptions

ADMIN_ROLES = ("admin", "super_admin")
ALL_ROLES = ("student", "support_admin", "admin", "super_admin")


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, list[str]] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    user: sqlite3.Row | None = None
    token: str | None = None

    def json(self) -> dict:
        if not self.body:
            return {}
        try:
            value = json.loads(self.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ValueError("request body must be valid JSON") from None
        if not isinstance(value, dict):
            raise ValueError("request body must be a JSON object")
        return value

    def param(self, name: str, default: str | None = None) -> str | None:
        values = self.query.get(name)
        return values[0] if values else default


@dataclass
class Response:
    status: int = 200
    data: Any = None
    raw: bytes | None = None
    content_type: str = "application/json"
    headers: dict[str, str] = field(default_factory=dict)


@dataclass
class Route:
    method: str
    pattern: re.Pattern
    handler: Callable[[Request], Response | dict | tuple[int, Any]]
    roles: tuple[str, ...] | None = ("student", "support_admin", "admin", "super_admin")
    public: bool = False

    def match(self, method: str, path: str):
        if self.method != method:
            return None
        match = self.pattern.fullmatch(path)
        return match.groupdict() if match else None


ROUTES: list[Route] = []


def route(method: str, pattern: str, roles: tuple[str, ...] | None = ALL_ROLES,
          public: bool = False):
    compiled = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", pattern) + "$")

    def decorator(fn):
        ROUTES.append(Route(method, compiled, fn, roles, public))
        return fn
    return decorator


def ok(data: Any, status: int = 200) -> Response:
    return Response(status, data)


def public_user(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "email": row["email"], "full_name": row["full_name"],
        "student_id": row["student_id"], "role": row["role"], "is_active": bool(row["is_active"]),
        "admin_notes": row["admin_notes"], "created_at": row["created_at"],
    }


def _doc(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "title": row["title"], "subject": row["subject"],
        "filename": row["filename"], "size_bytes": row["size_bytes"],
        "status": row["status"], "question_count": row["question_count"],
        "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def _question(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "position": row["position"], "text": row["text"],
        "qtype": row["qtype"], "marks": row["marks"], "readable": bool(row["readable"]),
        "confidence": row["confidence"], "answer_text": row["answer_text"],
        "answer_uncertain": bool(row["answer_uncertain"]), "updated_at": row["updated_at"],
    }


def _token_from(headers: dict[str, str]) -> str | None:
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    cookie = headers.get("cookie", "")
    for part in cookie.split(";"):
        if part.strip().startswith("pp_session="):
            return part.strip().split("=", 1)[1]
    return None


def handle(method: str, path: str, headers: dict[str, str] | None = None,
           body: bytes = b"", query_string: str = "") -> Response:
    method = method.upper()
    path = "/" + path.strip("/") if path.strip("/") else "/"
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    query = parse_qs(query_string)

    matched = None
    params: dict[str, str] = {}
    for candidate in ROUTES:
        found = candidate.match(method, path)
        if found is not None:
            matched, params = candidate, found
            break
    if matched is None:
        return ok({"error": "endpoint not found"}, 404)

    token = _token_from(headers)
    user = user_from_token(token)
    conf = subscriptions.public_config()
    if conf["maintenance_mode"] and not matched.public and not (
        user and require_role(user, *ADMIN_ROLES)
    ):
        return ok({"error": "maintenance mode is active", "code": "maintenance"}, 503)
    if not matched.public:
        if user is None:
            return ok({"error": "authentication required", "code": "unauthorized"}, 401)
        if not user["is_active"]:
            return ok({"error": "account suspended", "code": "suspended"}, 403)
        if matched.roles and not require_role(user, *matched.roles):
            return ok({"error": "insufficient permissions", "code": "forbidden"}, 403)

    request = Request(method, path, query, headers, body, user, token)
    try:
        result = matched.handler(request, **params) if params else matched.handler(request)
        if isinstance(result, Response):
            return result
        if isinstance(result, tuple):
            return ok(result[0], result[1])
        return ok(result)
    except ValueError as exc:
        return ok({"error": str(exc), "code": "invalid_input"}, 400)
    except LookupError as exc:
        return ok({"error": str(exc), "code": "not_found"}, 404)
    except PermissionError as exc:
        return ok({"error": str(exc), "code": "forbidden"}, 403)
    except payments.PaymentError as exc:
        return ok({"error": str(exc), "code": "payment_error"}, 402)
    except FileNotFoundError as exc:
        return ok({"error": str(exc), "code": "not_found"}, 404)
    except Exception:  # noqa: BLE001
        traceback.print_exc(file=sys.stderr)
        return ok({"error": "internal server error", "code": "internal"}, 500)


# ---------------------------------------------------------------------------
# Public / auth
# ---------------------------------------------------------------------------

@route("GET", "/api/health", public=True)
def health(request: Request):
    with session() as conn:
        conn.execute("SELECT 1").fetchone()
    return {
        "status": "ok", "service": "pharmaprep-api", "time": iso(),
        "maintenance": subscriptions.public_config()["maintenance_mode"],
    }


@route("GET", "/api/config/public", public=True)
def public_config(request: Request):
    return subscriptions.public_config()


@route("POST", "/api/auth/register", public=True)
def register(request: Request):
    conf = subscriptions.public_config()
    if not conf["registration_enabled"]:
        raise PermissionError("registration is currently closed")
    data = request.json()
    email = str(data.get("email", "")).strip().lower()
    password = data.get("password", "")
    full_name = str(data.get("full_name", "")).strip()
    student_id = str(data.get("student_id", "")).strip() or None
    if not valid_email(email):
        raise ValueError("enter a valid email address")
    if not full_name or len(full_name) > 120:
        raise ValueError("enter your full name")
    if not isinstance(password, str) or len(password) < 8:
        raise ValueError("password must be at least 8 characters")
    with transaction() as conn:
        if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            raise ValueError("an account with this email already exists")
        user_id = "usr_" + secrets.token_hex(10)
        conn.execute(
            """INSERT INTO users(id,email,password_hash,full_name,student_id,role,created_at)
               VALUES (?,?,?,?,?,'student',?)""",
            (user_id, email, hash_password(password), full_name, student_id, iso()),
        )
        token = create_session(conn, user_id)
        row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return {"token": token, "user": public_user(row)}


@route("POST", "/api/auth/login", public=True)
def login(request: Request):
    data = request.json()
    email = str(data.get("email", "")).strip().lower()
    password = data.get("password", "")
    with session() as conn:
        row = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not row or not isinstance(password, str) or not verify_password(password, row["password_hash"]):
        return {"error": "invalid email or password", "code": "invalid_credentials"}, 401
    if not row["is_active"]:
        return {"error": "account suspended", "code": "suspended"}, 403
    with transaction() as conn:
        token = create_session(conn, row["id"])
    return {"token": token, "user": public_user(row)}


@route("POST", "/api/auth/logout")
def logout(request: Request):
    with transaction() as conn:
        revoke_session(conn, request.token)
    return {"ok": True}


@route("GET", "/api/auth/me")
def me(request: Request):
    with session() as conn:
        sub = subscriptions.effective(conn, request.user["id"])
    return {"user": public_user(request.user), "subscription": sub}


@route("PATCH", "/api/auth/me")
def update_me(request: Request):
    data = request.json()
    updates, args = [], []
    if "full_name" in data:
        name = str(data["full_name"]).strip()
        if not (1 <= len(name) <= 120):
            raise ValueError("name must be between 1 and 120 characters")
        updates.append("full_name=?")
        args.append(name)
    if "student_id" in data:
        student_id = str(data["student_id"]).strip()[:60] or None
        updates.append("student_id=?")
        args.append(student_id)
    with transaction() as conn:
        if updates:
            conn.execute("UPDATE users SET " + ",".join(updates) + " WHERE id=?", args + [request.user["id"]])
        row = conn.execute("SELECT * FROM users WHERE id=?", (request.user["id"],)).fetchone()
    return {"user": public_user(row)}


# ---------------------------------------------------------------------------
# Student documents
# ---------------------------------------------------------------------------

@route("GET", "/api/documents")
def list_documents(request: Request):
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM documents WHERE user_id=? ORDER BY created_at DESC", (request.user["id"],)
        ).fetchall()
    return {"documents": [_doc(row) for row in rows]}


@route("POST", "/api/documents")
def upload_document(request: Request):
    data = request.json()
    conf = subscriptions.public_config()
    raw = documents.validate_upload(
        str(data.get("filename", "")), str(data.get("mime", "")),
        str(data.get("content_base64", "")), conf["upload_limit_mb"],
    )
    title = str(data.get("title", "")).strip() or Path_filename(data.get("filename", ""))
    subject = str(data.get("subject", "")).strip() or "General Pharmacology"
    with transaction() as conn:
        doc = documents.create_document(conn, request.user, str(data["filename"]),
                                        str(data.get("mime", "")), title, subject, raw)
    return {"document": _doc(doc)}, 201


def Path_filename(filename: str) -> str:
    return re.sub(r"[_-]+", " ", os.path.basename(str(filename))).rsplit(".", 1)[0][:160]


@route("GET", "/api/documents/{doc_id}")
def get_document(request: Request, doc_id: str):
    with session() as conn:
        doc = conn.execute(
            "SELECT * FROM documents WHERE id=? AND user_id=?", (doc_id, request.user["id"])
        ).fetchone()
        if not doc:
            raise LookupError("document not found")
        questions = conn.execute(
            "SELECT * FROM questions WHERE document_id=? ORDER BY position", (doc_id,)
        ).fetchall()
    return {"document": _doc(doc), "questions": [_question(q) for q in questions]}


@route("DELETE", "/api/documents/{doc_id}")
def delete_document(request: Request, doc_id: str):
    with transaction() as conn:
        doc = conn.execute(
            "SELECT * FROM documents WHERE id=? AND user_id=?", (doc_id, request.user["id"])
        ).fetchone()
        if not doc:
            raise LookupError("document not found")
        conn.execute("DELETE FROM documents WHERE id=?", (doc_id,))
        audit.log(conn, request.user, "document_delete", "document", doc_id, "owner deleted document")
    return {"ok": True}


@route("POST", "/api/documents/{doc_id}/process")
def process_document(request: Request, doc_id: str):
    with transaction() as conn:
        doc = conn.execute(
            "SELECT * FROM documents WHERE id=? AND user_id=?", (doc_id, request.user["id"])
        ).fetchone()
        if not doc:
            raise LookupError("document not found")
        return documents.process_document(conn, doc, request.user)


@route("POST", "/api/documents/{doc_id}/extract")
def extract_document(request: Request, doc_id: str):
    with transaction() as conn:
        doc = conn.execute(
            "SELECT * FROM documents WHERE id=? AND user_id=?", (doc_id, request.user["id"])
        ).fetchone()
        if not doc:
            raise LookupError("document not found")
        return documents.extract_document(conn, doc, request.user)


@route("POST", "/api/documents/{doc_id}/generate")
def generate_answers(request: Request, doc_id: str):
    with transaction() as conn:
        doc = conn.execute(
            "SELECT * FROM documents WHERE id=? AND user_id=?", (doc_id, request.user["id"])
        ).fetchone()
        if not doc:
            raise LookupError("document not found")
        return documents.generate_answers(conn, doc, request.user, bool(request.json().get("force")))


@route("POST", "/api/questions/{q_id}/regenerate")
def regenerate_answer(request: Request, q_id: str):
    with transaction() as conn:
        question = conn.execute(
            "SELECT * FROM questions WHERE id=? AND user_id=?", (q_id, request.user["id"])
        ).fetchone()
        if not question:
            raise LookupError("question not found")
        doc = conn.execute(
            "SELECT * FROM documents WHERE id=? AND user_id=?", (question["document_id"], request.user["id"])
        ).fetchone()
        if not doc:
            raise LookupError("document not found")
        result = documents.regenerate_answer(conn, question, doc, request.user)
        row = conn.execute("SELECT * FROM questions WHERE id=?", (q_id,)).fetchone()
    return {**result, "question": _question(row)}


@route("PATCH", "/api/questions/{q_id}")
def update_question(request: Request, q_id: str):
    data = request.json()
    with transaction() as conn:
        question = conn.execute(
            "SELECT * FROM questions WHERE id=? AND user_id=?", (q_id, request.user["id"])
        ).fetchone()
        if not question:
            raise LookupError("question not found")
        answer = data.get("answer_text", question["answer_text"])
        if not isinstance(answer, str) or len(answer) > 40000:
            raise ValueError("answer must be text under 40000 characters")
        text = data.get("text", question["text"])
        if not isinstance(text, str) or not (1 <= len(text) <= 4000):
            raise ValueError("question text must be between 1 and 4000 characters")
        marks = data.get("marks", question["marks"])
        try:
            marks = float(marks)
        except (ValueError, TypeError):
            raise ValueError("marks must be a number") from None
        if not (0 < marks <= 100):
            raise ValueError("marks must be between 0 and 100")
        uncertain = data.get("answer_uncertain", question["answer_uncertain"])
        conn.execute(
            """UPDATE questions SET text=?, marks=?, answer_text=?, answer_uncertain=?, updated_at=?
               WHERE id=?""",
            (text, marks, answer, int(bool(uncertain)), iso(), q_id),
        )
        row = conn.execute("SELECT * FROM questions WHERE id=?", (q_id,)).fetchone()
    return {"question": _question(row)}


@route("POST", "/api/documents/{doc_id}/export")
def export_pdf(request: Request, doc_id: str):
    with transaction() as conn:
        doc = conn.execute(
            "SELECT * FROM documents WHERE id=? AND user_id=?", (doc_id, request.user["id"])
        ).fetchone()
        if not doc:
            raise LookupError("document not found")
        export = documents.export_document(conn, doc, request.user)
    return {"export": {"id": export["id"], "filename": export["filename"],
                       "download_url": f"/api/exports/{export['id']}"}}, 201


@route("GET", "/api/exports/{export_id}")
def download_export(request: Request, export_id: str):
    with session() as conn:
        export = conn.execute(
            "SELECT * FROM exports WHERE id=? AND user_id=?", (export_id, request.user["id"])
        ).fetchone()
    if not export:
        raise LookupError("export not found")
    path = cfg.EXPORT_DIR / export["filename"]
    if not path.exists():
        raise LookupError("export file is missing")
    return Response(200, raw=path.read_bytes(),
                    content_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{export["filename"]}"'})


# ---------------------------------------------------------------------------
# Subscriptions, payments
# ---------------------------------------------------------------------------

@route("GET", "/api/exports")
def list_exports(request: Request):
    with session() as conn:
        rows = conn.execute(
            """SELECT e.*, d.title AS document_title FROM exports e
               JOIN documents d ON d.id=e.document_id
               WHERE e.user_id=? ORDER BY e.created_at DESC""", (request.user["id"],)
        ).fetchall()
    return {"exports": [{
        "id": row["id"], "document_id": row["document_id"], "document_title": row["document_title"],
        "filename": row["filename"], "created_at": row["created_at"],
        "download_url": f"/api/exports/{row['id']}",
    } for row in rows]}


@route("POST", "/api/payments/sandbox/confirm")
def sandbox_confirm(request: Request):
    """Server-side test-gateway callback. Available only in SANDBOX mode."""
    conf = subscriptions.public_config()
    if payments.active_provider_name() != "sandbox":
        raise PermissionError("sandbox payments are disabled")
    order_id = str(request.json().get("order_id", ""))
    with session() as conn:
        order = conn.execute(
            "SELECT * FROM orders WHERE id=? AND user_id=? AND status='created'",
            (order_id, request.user["id"]),
        ).fetchone()
    if not order:
        raise LookupError("order not found or already processed")
    provider = payments.SandboxProvider()
    payment_id = "sandbox_pay_" + secrets.token_hex(8)
    signature = provider.sign(
        provider.signature_payload(order_id, payment_id, order["amount_paise"]),
        cfg.SANDBOX_SECRET,
    )
    return {"payment_id": payment_id, "signature": signature, "amount_paise": order["amount_paise"],
            "mode": "sandbox"}


@route("GET", "/api/subscription")
def my_subscription(request: Request):
    with session() as conn:
        sub = subscriptions.effective(conn, request.user["id"])
        payments_rows = conn.execute(
            "SELECT * FROM payments WHERE user_id=? ORDER BY created_at DESC", (request.user["id"],)
        ).fetchall()
    return {
        "subscription": sub,
        "config": subscriptions.public_config(),
        "payments": [{
            "id": p["id"], "amount_paise": p["amount_paise"], "status": p["status"],
            "provider": p["provider"], "gateway_ref": p["gateway_ref"],
            "created_at": p["created_at"],
        } for p in payments_rows],
    }


@route("POST", "/api/subscription/redeem")
def redeem_code(request: Request):
    code = str(request.json().get("code", "")).strip()
    with transaction() as conn:
        sub = subscriptions.redeem(conn, request.user["id"], code)
    return {"subscription": sub}


@route("POST", "/api/payments/create-order")
def create_order(request: Request):
    conf = subscriptions.public_config()
    if not conf["paid_enabled"]:
        raise PermissionError("paid subscriptions are temporarily disabled")
    name = payments.active_provider_name()
    provider = payments.provider(name)
    amount = conf["price_paise"]
    order = provider.create_order(amount, conf["currency"], f"pp_{request.user['id']}_{secrets.token_hex(4)}")
    with transaction() as conn:
        conn.execute(
            """INSERT INTO orders(id,user_id,amount_paise,currency,provider,status,created_at,expires_at)
               VALUES (?,?,?,?,?,'created',?,?)""",
            (order["id"], request.user["id"], amount, conf["currency"], name, iso(),
             iso(utcnow() + timedelta(minutes=payments.ORDER_TTL_MINUTES))),
        )
        conn.execute(
            """INSERT INTO payments(id,user_id,amount_paise,currency,status,provider,
                                     provider_order_id,created_at)
               VALUES (?,?,?,?,'created',?,?,?)""",
            ("pay_" + secrets.token_hex(9), request.user["id"], amount, conf["currency"],
             name, order["id"], iso()),
        )
    return {"order": order, "config": {"price_paise": amount, "currency": conf["currency"],
                                       "duration_days": conf["duration_days"], "mode": order["mode"]}}


@route("POST", "/api/payments/verify")
def verify_payment(request: Request):
    data = request.json()
    order_id = str(data.get("order_id", ""))
    with transaction() as conn:
        order = conn.execute(
            """SELECT * FROM orders WHERE id=? AND user_id=? AND status='created'""",
            (order_id, request.user["id"]),
        ).fetchone()
        if not order:
            raise LookupError("order not found or already processed")
        if parse_iso(order["expires_at"]) < utcnow():
            conn.execute("UPDATE orders SET status='expired' WHERE id=?", (order_id,))
            raise ValueError("order has expired — create a new one")
        provider = payments.provider(order["provider"])
        verified, payment_id, gateway_ref = provider.verify({
            "order_id": order_id,
            "payment_id": str(data.get("payment_id", "")),
            "amount_paise": order["amount_paise"],
            "signature": str(data.get("signature", "")),
        })
        if not verified:
            # Record the failure for audit, but keep the order retryable: a client
            # glitch must not permanently lock a student out of a valid payment.
            conn.execute(
                """UPDATE payments SET status='failed',
                      failure_reason='signature or capture verification failed'
                   WHERE provider_order_id=? AND status='created'""", (order_id,),
            )
            return {"error": "payment could not be verified", "code": "verification_failed"}, 402
        conn.execute("UPDATE orders SET status='paid' WHERE id=?", (order_id,))
        conn.execute(
            """UPDATE payments SET status='captured', provider_payment_id=?, gateway_ref=?, verified_at=?
               WHERE provider_order_id=?""", (payment_id, gateway_ref, iso(), order_id),
        )
        conf = subscriptions.public_config(conn)
        sub = subscriptions.grant(
            conn, request.user["id"], conf["duration_days"], "verified payment",
            {"id": request.user["id"], "role": "student"},
            "paid", f"payment:{order_id}",
        )
        conn.execute(
            "UPDATE subscriptions SET source=? WHERE id=?", (f"payment:{order_id}", sub["id"])
        )
    return {"ok": True, "subscription": sub, "gateway_ref": gateway_ref}


@route("POST", "/api/payments/webhook/{provider_name}", public=True)
def payment_webhook(request: Request, provider_name: str):
    if provider_name != "razorpay":
        return {"error": "unknown provider"}, 404
    provider = payments.provider("razorpay")
    raw = request.body
    signature = request.headers.get("x-razorpay-signature", "")
    event = provider.verify_webhook(raw, signature)  # type: ignore[attr-defined]
    if not event:
        return {"error": "invalid webhook signature"}, 401
    event_id = event.get("event_id") or event.get("id") or hashlib_id(raw)
    payload = event.get("payload", {}).get("payment", {}).get("entity", {})
    order_id = payload.get("order_id", "")
    status = payload.get("status", "")
    with transaction() as conn:
        if conn.execute("SELECT 1 FROM audit_logs WHERE target_id=? AND action='webhook_event'", (event_id,)).fetchone():
            return {"ok": True, "duplicate": True}  # idempotent: never double-activate
        audit.log(conn, {"id": "webhook", "role": "system"}, "webhook_event", "payment",
                  event_id, f"status={status} order={order_id}")
        if status == "captured" and order_id:
            order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if order and order["status"] in ("created", "paid"):
                expected = int(payload.get("amount", order["amount_paise"]))
                if expected == order["amount_paise"]:
                    with session() as inner:
                        conf = subscriptions.public_config(inner)
                    subscriptions.grant(
                        conn, order["user_id"], conf["duration_days"], "verified webhook",
                        {"id": "webhook", "role": "system"}, "paid", f"webhook:{order_id}",
                    )
                    conn.execute("UPDATE orders SET status='paid' WHERE id=?", (order_id,))
                    conn.execute(
                        """UPDATE payments SET status='captured', provider_payment_id=?, gateway_ref=?, verified_at=?
                           WHERE provider_order_id=?""",
                        (payload.get("id", ""), payload.get("id", ""), iso(), order_id),
                    )
    return {"ok": True}


def hashlib_id(raw: bytes) -> str:
    import hashlib
    return "evt_" + hashlib.sha256(raw).hexdigest()[:24]


# ---------------------------------------------------------------------------
# Student progress
# ---------------------------------------------------------------------------

@route("GET", "/api/progress")
def progress(request: Request):
    user_id = request.user["id"]
    with session() as conn:
        days = [row[0] for row in conn.execute(
            "SELECT DISTINCT substr(created_at,1,10) FROM usage_records WHERE user_id=? ORDER BY 1", (user_id,)
        )]
        streak = _streak(days)
        week = [{"date": (utcnow() - timedelta(days=i)).strftime("%Y-%m-%d"),
                 "activities": days.count((utcnow() - timedelta(days=i)).strftime("%Y-%m-%d"))}
                for i in range(6, -1, -1)]
        docs = conn.execute(
            "SELECT subject, question_count FROM documents WHERE user_id=?", (user_id,)
        ).fetchall()
        total = sum(row["question_count"] for row in docs)
        edited = conn.execute(
            """SELECT COUNT(*) FROM questions q JOIN documents d ON d.id=q.document_id
               WHERE q.user_id=? AND q.answer_text<>''""", (user_id,)
        ).fetchone()[0]
        subjects: dict[str, dict] = {}
        for row in docs:
            entry = subjects.setdefault(row["subject"], {"subject": row["subject"], "questions": 0, "documents": 0})
            entry["questions"] += row["question_count"]
            entry["documents"] += 1
    return {
        "streak": streak, "week": week, "total_questions": total,
        "completed_answers": edited,
        "completion": round(edited / total * 100) if total else 0,
        "subjects": [
            {**entry, "mastery": min(100, round(entry["questions"] / 30 * 100))}
            for entry in subjects.values()
        ],
        "achievements": _achievements(streak, edited, total),
    }


def _streak(days: list[str]) -> int:
    """Consecutive days ending today or yesterday. Missing days never penalise."""
    if not days:
        return 0
    unique = sorted(set(days), reverse=True)
    today = utcnow().date()
    start = 0 if unique[0] == str(today) else (1 if unique[0] == str(today - timedelta(days=1)) else -1)
    if start < 0:
        return 0
    count = 0
    cursor = today - timedelta(days=start)
    for day in unique:
        if day == str(cursor):
            count += 1
            cursor -= timedelta(days=1)
        elif day < str(cursor):
            break
    return count


def _achievements(streak: int, edited: int, total: int) -> list[dict]:
    candidates = [
        ("streak_3", "3-day study streak", streak >= 3),
        ("streak_7", "7-day study streak", streak >= 7),
        ("answers_10", "10 answers written", edited >= 10),
        ("questions_25", "25 questions extracted", total >= 25),
    ]
    return [{"id": key, "title": title, "earned": won} for key, title, won in candidates]


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------

def _date_bounds(request: Request):
    end = parse_iso(request.param("to")) or utcnow() + timedelta(days=1)
    start = parse_iso(request.param("from")) or utcnow() - timedelta(days=30)
    return iso(start), iso(end)


@route("GET", "/api/admin/overview", ADMIN_ROLES)
def admin_overview(request: Request):
    start, end = _date_bounds(request)
    with session() as conn:
        def scalar(sql: str, args=()):
            return conn.execute(sql, args).fetchone()[0]
        counts = {
            "total_users": scalar("SELECT COUNT(*) FROM users WHERE role='student'"),
            "active_subscriptions": scalar("SELECT COUNT(DISTINCT user_id) FROM subscriptions WHERE active=1 AND (expires_at IS NULL OR expires_at>?)", (iso(),)),
            "expired_subscriptions": scalar("SELECT COUNT(*) FROM subscriptions WHERE active=0"),
            "free_subscriptions": scalar("SELECT COUNT(*) FROM subscriptions WHERE active=1 AND plan_type='free'"),
            "paid_subscribers": scalar("SELECT COUNT(*) FROM subscriptions WHERE active=1 AND plan_type='paid'"),
            "successful_payments": scalar("SELECT COUNT(*) FROM payments WHERE status='captured'"),
            "failed_payments": scalar("SELECT COUNT(*) FROM payments WHERE status='failed'"),
            "refund_total_paise": scalar("SELECT COALESCE(SUM(amount_paise),0) FROM refunds"),
            "new_registrations": scalar("SELECT COUNT(*) FROM users WHERE created_at BETWEEN ? AND ?", (start, end)),
            "ai_operations": scalar("SELECT COUNT(*) FROM usage_records WHERE action='process_document' AND created_at BETWEEN ? AND ?", (start, end)),
            "exports": scalar("SELECT COUNT(*) FROM usage_records WHERE action='export_pdf' AND created_at BETWEEN ? AND ?", (start, end)),
            "monthly_revenue_paise": scalar("SELECT COALESCE(SUM(amount_paise),0) FROM payments WHERE status='captured' AND created_at BETWEEN ? AND ?", (start, end)),
        }
        revenue = [
            {"month": row["month"], "paise": row["paise"]}
            for row in conn.execute(
                """SELECT substr(created_at,1,7) AS month, SUM(amount_paise) AS paise FROM payments
                   WHERE status='captured' GROUP BY month ORDER BY month DESC LIMIT 12"""
            )
        ]
        signups = [
            {"date": row["date"], "count": row["count"]}
            for row in conn.execute(
                """SELECT substr(created_at,1,10) AS date, COUNT(*) AS count FROM users
                   WHERE created_at BETWEEN ? AND ? GROUP BY date ORDER BY date""", (start, end)
            )
        ]
    return {"counts": counts, "revenue": revenue, "signups": signups,
            "health": {"status": "ok", "maintenance": subscriptions.public_config()["maintenance_mode"]}}


@route("GET", "/api/admin/users", ADMIN_ROLES)
def admin_users(request: Request):
    q = (request.param("q") or "").strip()
    role = request.param("role") or ""
    status = request.param("status") or ""
    limit = min(200, max(1, int(request.param("limit", "50") or 50)))
    offset = max(0, int(request.param("offset", "0") or 0))
    clauses, args = [], []
    if q:
        clauses.append("(full_name LIKE ? OR email LIKE ? OR student_id LIKE ?)")
        args += [f"%{q}%"] * 3
    if role:
        clauses.append("role=?")
        args.append(role)
    if status == "active":
        clauses.append("is_active=1")
    elif status == "suspended":
        clauses.append("is_active=0")
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with session() as conn:
        total = conn.execute("SELECT COUNT(*) FROM users" + where, args).fetchone()[0]
        rows = conn.execute(
            "SELECT * FROM users" + where + " ORDER BY created_at DESC LIMIT ? OFFSET ?",
            args + [limit, offset],
        ).fetchall()
        result = []
        for row in rows:
            sub = subscriptions.effective(conn, row["id"])
            result.append({**public_user(row), "subscription": sub})
    return {"users": result, "total": total, "limit": limit, "offset": offset}


@route("GET", "/api/admin/users/{user_id}", ADMIN_ROLES)
def admin_user_detail(request: Request, user_id: str):
    with session() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            raise LookupError("user not found")
        subs = [dict(s) for s in conn.execute(
            "SELECT * FROM subscriptions WHERE user_id=? ORDER BY created_at DESC", (user_id,)
        )]
        docs = [_doc(d) for d in conn.execute(
            "SELECT * FROM documents WHERE user_id=? ORDER BY created_at DESC LIMIT 10", (user_id,)
        )]
        support = [dict(a) for a in conn.execute(
            "SELECT action, detail, created_at FROM audit_logs WHERE target_id=? ORDER BY created_at DESC LIMIT 10", (user_id,)
        )]
    return {"user": public_user(row), "subscriptions": subs, "documents": docs, "support_history": support}


@route("PATCH", "/api/admin/users/{user_id}", ADMIN_ROLES)
def admin_update_user(request: Request, user_id: str):
    data = request.json()
    with transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            raise LookupError("user not found")
        updates, changes = [], []
        if "is_active" in data:
            updates.append("is_active=?")
            changes.append(int(bool(data["is_active"])))
        if "admin_notes" in data:
            updates.append("admin_notes=?")
            changes.append(str(data["admin_notes"])[:2000])
        if "role" in data:
            new_role = data["role"]
            if new_role not in ALL_ROLES:
                raise ValueError("invalid role")
            if new_role in ("admin", "super_admin") and not require_role(request.user, "super_admin"):
                raise PermissionError("only the Super Admin can create or promote administrators")
            if row["role"] == "super_admin" and new_role != "super_admin" and not require_role(request.user, "super_admin"):
                raise PermissionError("only the Super Admin can change a Super Admin role")
            updates.append("role=?")
            changes.append(new_role)
        if updates:
            conn.execute("UPDATE users SET " + ",".join(updates) + " WHERE id=?", changes + [user_id])
        audit.log(conn, request.user, "user_update", "user", user_id, ",".join(updates))
        updated = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if "is_active" in data and not data["is_active"]:
            revoke_all_sessions(conn, user_id)
    return {"user": public_user(updated)}


@route("POST", "/api/admin/users/{user_id}/grant", ADMIN_ROLES)
def admin_grant(request: Request, user_id: str):
    data = request.json()
    days = data.get("days")
    if days is not None:
        days = int(days)
    reason = str(data.get("reason", "administrative grant")).strip()
    with transaction() as conn:
        if not conn.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
            raise LookupError("user not found")
        sub = subscriptions.grant(conn, user_id, days, reason, request.user)
    return {"subscription": sub}


@route("POST", "/api/admin/users/{user_id}/extend", ADMIN_ROLES)
def admin_extend(request: Request, user_id: str):
    days = int(request.json().get("days", 0))
    with transaction() as conn:
        if not conn.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
            raise LookupError("user not found")
        sub = subscriptions.extend(conn, user_id, days, request.user)
    return {"subscription": sub}


@route("POST", "/api/admin/grants/bulk", ADMIN_ROLES)
def admin_bulk_grant(request: Request):
    data = request.json()
    ids = data.get("user_ids", [])
    if not isinstance(ids, list) or not ids or len(ids) > 200:
        raise ValueError("select between 1 and 200 users")
    days = data.get("days")
    days = int(days) if days is not None else None
    reason = str(data.get("reason", "bulk administrative grant")).strip()
    results = []
    with transaction() as conn:
        for uid in ids:
            if conn.execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone():
                results.append({"user_id": uid,
                                "subscription": subscriptions.grant(conn, uid, days, reason, request.user)})
    return {"granted": len(results), "results": results}


@route("GET", "/api/admin/grants", ADMIN_ROLES)
def admin_grants(request: Request):
    with session() as conn:
        rows = conn.execute(
            """SELECT g.*, u.email, u.full_name FROM free_grants g JOIN users u ON u.id=g.user_id
               ORDER BY g.created_at DESC LIMIT 200"""
        ).fetchall()
    return {"grants": [dict(row) for row in rows]}


@route("POST", "/api/admin/codes", ADMIN_ROLES)
def admin_create_code(request: Request):
    data = request.json()
    with transaction() as conn:
        code = subscriptions.create_code(
            conn, str(data.get("code", "")), int(data.get("duration_days", 30)),
            int(data.get("max_uses", 10)), data.get("expires_at"), request.user,
            str(data.get("note", "")),
        )
    return {"code": code}, 201


@route("GET", "/api/admin/codes", ADMIN_ROLES)
def admin_codes(request: Request):
    with session() as conn:
        rows = conn.execute("SELECT * FROM promo_codes ORDER BY created_at DESC").fetchall()
    return {"codes": [dict(row) for row in rows]}


@route("GET", "/api/admin/payments", ADMIN_ROLES)
def admin_payments(request: Request):
    with session() as conn:
        rows = conn.execute(
            """SELECT p.*, u.email, u.full_name FROM payments p JOIN users u ON u.id=p.user_id
               ORDER BY p.created_at DESC LIMIT 300"""
        ).fetchall()
        refunds = [dict(r) for r in conn.execute("SELECT * FROM refunds ORDER BY created_at DESC LIMIT 100")]
    return {"payments": [dict(row) for row in rows], "refunds": refunds}


@route("POST", "/api/admin/payments/{payment_id}/refund", ADMIN_ROLES)
def admin_refund(request: Request, payment_id: str):
    if not require_role(request.user, "admin", "super_admin"):
        raise PermissionError("insufficient permissions")
    data = request.json()
    reason = str(data.get("reason", "administrative refund")).strip()
    with transaction() as conn:
        payment = conn.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone()
        if not payment:
            raise LookupError("payment not found")
        if payment["status"] != "captured":
            raise ValueError("only captured payments can be refunded")
        if conn.execute("SELECT 1 FROM refunds WHERE payment_id=?", (payment_id,)).fetchone():
            raise ValueError("this payment has already been refunded")
        provider = payments.provider(payment["provider"])
        refund_id = provider.refund(payment["gateway_ref"] or "", payment["amount_paise"], reason)
        conn.execute(
            """INSERT INTO refunds(id,payment_id,amount_paise,reason,status,processed_by,created_at)
               VALUES (?,?,?,?,'processed',?,?)""",
            (refund_id, payment_id, payment["amount_paise"], reason, request.user["id"], iso()),
        )
        conn.execute("UPDATE payments SET status='refunded' WHERE id=?", (payment_id,))
        audit.log(conn, request.user, "refund", "payment", payment_id,
                  f"amount={payment['amount_paise']} reason={reason[:100]} refund={refund_id}")
    return {"ok": True, "refund_id": refund_id}


@route("GET", "/api/admin/audit", ADMIN_ROLES)
def admin_audit(request: Request):
    with session() as conn:
        rows = conn.execute("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT 500").fetchall()
    return {"logs": [dict(row) for row in rows]}


@route("GET", "/api/admin/config", ADMIN_ROLES)
def admin_config(request: Request):
    cfg_map = config_map()
    if "ai_provider" in cfg_map and cfg_map["ai_provider"] == "openai_compatible":
        cfg_map["ai_key_configured"] = bool(os.environ.get("OPENAI_API_KEY"))
    cfg_map["payment_key_configured"] = bool(os.environ.get("RAZORPAY_KEY_ID"))
    return {"config": cfg_map}


@route("PATCH", "/api/admin/config", ADMIN_ROLES)
def admin_set_config(request: Request):
    data = request.json()
    result = {}
    with transaction() as conn:
        for key, value in data.items():
            if key in ("product_name", "price_paise", "duration_days", "currency", "paid_enabled",
                       "registration_enabled", "maintenance_mode", "payment_provider", "ai_provider",
                       "upload_limit_mb", "daily_processing_limit", "support_email", "terms_url",
                       "privacy_url", "brand_accent"):
                result = subscriptions.set_config(key, value, request.user)
            elif key == "new_super_admin_password":
                raise ValueError("passwords cannot be changed through the config endpoint")
    return {"config": result}


@route("GET", "/api/admin/announcements", ("student", "support_admin", "admin", "super_admin"))
def get_announcements(request: Request):
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM announcements WHERE active=1 ORDER BY created_at DESC LIMIT 5"
        ).fetchall()
    return {"announcements": [dict(row) for row in rows]}


@route("POST", "/api/admin/announcements", ADMIN_ROLES)
def post_announcement(request: Request):
    data = request.json()
    title = str(data.get("title", "")).strip()
    body = str(data.get("body", "")).strip()
    if not title or not body:
        raise ValueError("title and body are required")
    with transaction() as conn:
        announcement_id = "ann_" + secrets.token_hex(8)
        conn.execute(
            """INSERT INTO announcements(id,title,body,active,created_by,created_at)
               VALUES (?,?,?,?,?,?)""",
            (announcement_id, title[:160], body[:2000], int(bool(data.get("active", True))),
             request.user["id"], iso()),
        )
        audit.log(conn, request.user, "announcement", "announcement", announcement_id, title[:120])
    return {"id": announcement_id}, 201
