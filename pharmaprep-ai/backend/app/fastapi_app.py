"""Production HTTP app: FastAPI + SQLAlchemy, intended for PostgreSQL deployment.

The Android on-device run path remains ``python -m app.server`` and stdlib SQLite.
"""
from __future__ import annotations

import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.database import SessionLocal, init_db
from app.models import Role, User
from app.routers import admin, auth, compat, documents, payments, platform, subscriptions
from app.security import decode_access_token, hash_password
from app.services.subscription import get_config as get_platform_config


def _enabled(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "on"}
    return bool(value)


def bootstrap_super_admin() -> None:
    email = settings.bootstrap_admin_email.strip().lower()
    password = settings.bootstrap_admin_password
    if not email or not password:
        print("[bootstrap] no super-admin secrets configured; no account created", file=sys.stderr)
        return
    db = SessionLocal()
    try:
        if db.query(User).filter(User.role == Role.super_admin).first():
            return
        if db.query(User).filter(User.email == email).first():
            print("[bootstrap] configured owner email is already in use; skipped", file=sys.stderr)
            return
        db.add(User(email=email, full_name="Platform Owner", student_id=None,
                    password_hash=hash_password(password), role=Role.super_admin))
        db.commit()
        print("[bootstrap] Super Admin created from deployment secrets", file=sys.stderr)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.is_production and len(settings.secret_key) < 32:
        raise RuntimeError("APP_SECRET_KEY must contain at least 32 characters in production")
    init_db()
    bootstrap_super_admin()
    yield


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Razorpay-Signature"],
)


@app.middleware("http")
async def request_size_limit(request, call_next):
    header = request.headers.get("content-length")
    if header:
        try:
            length = int(header)
        except ValueError:
            return JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)
        max_bytes = settings.max_upload_mb * 1024 * 1024 * 4 // 3 + 65536
        if length < 0 or length > max_bytes:
            return JSONResponse({"detail": "Request body exceeds the configured limit"}, status_code=413)
    return await call_next(request)


@app.middleware("http")
async def maintenance_gate(request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in {
        "/api/auth/register", "/api/auth/login", "/api/config/public", "/api/platform/health",
    }:
        db = SessionLocal()
        try:
            if _enabled(get_platform_config(db).get("maintenance_mode", False)):
                token_header = request.headers.get("Authorization", "")
                token = token_header[7:].strip() if token_header.lower().startswith("bearer ") else ""
                try:
                    subject = int(decode_access_token(token)["sub"]) if token else 0
                except (ValueError, TypeError, KeyError):
                    subject = 0
                actor = db.get(User, subject) if subject else None
                if actor is None or not actor.is_active or actor.role not in {Role.admin, Role.super_admin}:
                    return JSONResponse({"detail": "Maintenance mode is active"}, status_code=503)
        finally:
            db.close()
    return await call_next(request)


for router in (compat.router, auth.router, documents.router, subscriptions.router, payments.router,
               admin.router, platform.router):
    app.include_router(router, prefix="/api")
