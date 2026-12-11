"""SQLite connection + relational schema.

The schema is intentionally portable: the same tables map cleanly to PostgreSQL.
Set PP_DATABASE_URL in deployment to swap engines (see ARCHITECTURE.md).
"""
from __future__ import annotations

import contextlib
import sqlite3
import threading
from typing import Iterator

from .config import DB_PATH

_local = threading.local()
_write_lock = threading.RLock()

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL,
    student_id TEXT,
    role TEXT NOT NULL DEFAULT 'student',
    is_active INTEGER NOT NULL DEFAULT 1,
    admin_notes TEXT NOT NULL DEFAULT '',
    suspension_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    plan_type TEXT NOT NULL,           -- paid | free | promo | lifetime
    source TEXT NOT NULL DEFAULT '',   -- payment:<id> | grant:<id> | code:<code>
    granted_by TEXT,
    reason TEXT NOT NULL DEFAULT '',
    starts_at TEXT NOT NULL,
    expires_at TEXT,                   -- NULL = lifetime
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_subs_user ON subscriptions(user_id, active);

CREATE TABLE IF NOT EXISTS payments (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    subscription_id TEXT,
    amount_paise INTEGER NOT NULL,
    currency TEXT NOT NULL DEFAULT 'INR',
    status TEXT NOT NULL,              -- created | captured | failed | refunded
    provider TEXT NOT NULL,            -- sandbox | razorpay
    provider_order_id TEXT NOT NULL,
    provider_payment_id TEXT,
    gateway_ref TEXT,
    failure_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    verified_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_payments_order ON payments(provider_order_id);

CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    amount_paise INTEGER NOT NULL,
    currency TEXT NOT NULL DEFAULT 'INR',
    provider TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'created',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS refunds (
    id TEXT PRIMARY KEY,
    payment_id TEXT NOT NULL REFERENCES payments(id),
    amount_paise INTEGER NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL,
    processed_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS promo_codes (
    code TEXT PRIMARY KEY,
    duration_days INTEGER NOT NULL,
    max_uses INTEGER NOT NULL,
    uses INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT,
    discount_percent INTEGER NOT NULL DEFAULT 100,
    active INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS redemptions (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL REFERENCES promo_codes(code),
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    subscription_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(code, user_id)
);

CREATE TABLE IF NOT EXISTS free_grants (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    granted_by TEXT NOT NULL,
    days INTEGER,                      -- NULL = lifetime
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    subject TEXT NOT NULL,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'uploaded',
    question_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_docs_user ON documents(user_id, created_at);

CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    text TEXT NOT NULL,
    qtype TEXT NOT NULL DEFAULT 'short',
    marks REAL NOT NULL DEFAULT 5,
    readable INTEGER NOT NULL DEFAULT 1,
    confidence REAL NOT NULL DEFAULT 1.0,
    answer_text TEXT NOT NULL DEFAULT '',
    answer_uncertain INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_questions_doc ON questions(document_id, position);

CREATE TABLE IF NOT EXISTS exports (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usage_records (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    actor_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL DEFAULT '',
    target_id TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_logs(created_at);

CREATE TABLE IF NOT EXISTS announcements (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

DEFAULT_CONFIG = {
    "product_name": "PharmaPrep AI",
    "price_paise": "5000",
    "duration_days": "90",
    "currency": "INR",
    "paid_enabled": "true",
    "registration_enabled": "true",
    "maintenance_mode": "false",
    "payment_provider": "sandbox",
    "ai_provider": "offline",
    "upload_limit_mb": "10",
    "daily_processing_limit": "30",
    "support_email": "support@pharmaprep.ai",
    "terms_url": "/terms",
    "privacy_url": "/privacy",
    "brand_accent": "#36A9FF",
}


def connect() -> sqlite3.Connection:
    # isolation_level=None => autocommit. Explicit transactions in transaction()
    # are then the only place atomicity is managed, so stray DML cannot leave an
    # implicit transaction open and poison a later BEGIN.
    conn = sqlite3.connect(str(DB_PATH), timeout=30, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


@contextlib.contextmanager
def session() -> Iterator[sqlite3.Connection]:
    if getattr(_local, "conn", None) is None:
        _local.conn = connect()
    conn = _local.conn
    try:
        yield conn
    finally:
        pass  # connection is reused per thread


@contextlib.contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """Reentrant write transaction: services may nest without a second BEGIN."""
    with session() as conn:
        with _write_lock:
            depth = getattr(_local, "tx_depth", 0)
            outermost = depth == 0
            if outermost:
                conn.execute("BEGIN IMMEDIATE")
            _local.tx_depth = depth + 1
            try:
                yield conn
                if outermost:
                    conn.commit()
            except BaseException:
                if outermost:
                    conn.rollback()
                raise
            finally:
                _local.tx_depth = depth


def init_db() -> None:
    with session() as conn:
        conn.executescript(SCHEMA)
        for key, value in DEFAULT_CONFIG.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_config(key, value) VALUES (?, ?)", (key, value)
            )
        conn.commit()


def config_map(conn: sqlite3.Connection | None = None) -> dict[str, str]:
    if conn is None:
        with session() as c:
            return config_map(c)
    return {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM app_config")}
