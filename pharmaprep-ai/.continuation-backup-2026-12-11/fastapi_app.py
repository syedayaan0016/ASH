"""Production HTTP app: FastAPI + SQLAlchemy, intended for PostgreSQL deployment.

The Android on-device run path remains ``python -m app.server`` and stdlib SQLite.
"""
from __future__ import annotations

import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import SessionLocal, init_db
from app.models import Role, User
from app.routers import admin, auth, documents, payments, platform, subscriptions
from app.security import hash_password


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
for router in (auth.router, documents.router, subscriptions.router, payments.router,
               admin.router, platform.router):
    app.include_router(router, prefix="/api")
