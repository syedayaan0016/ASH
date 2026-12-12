"""Idempotent, privacy-minimal payment event ledger (SQLite, stdlib only).

Only routing/billing metadata is stored: provider, event id, event type,
amount, currency and status. Raw webhook payloads, customer details and any
card data are deliberately never persisted.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parents[1] / "automation" / "state" / "payments.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS payment_events (
    event_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    event_type TEXT NOT NULL,
    amount_minor INTEGER,
    currency TEXT,
    status TEXT,
    received_at TEXT NOT NULL
)
"""


def ledger_path(path=None):
    if path is not None:
        return Path(path)
    override = os.getenv("ASH_PAYMENTS_DB")
    return Path(override) if override else DEFAULT_DB


def _connect(path=None):
    target = ledger_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(target), timeout=10)
    connection.execute(SCHEMA)
    return connection


def record_event(event_id, provider, event_type, amount_minor=None,
                 currency=None, status=None, path=None):
    """Record an event once. Returns True when inserted, False on replay."""
    if not event_id or not provider or not event_type:
        raise ValueError("event_id, provider and event_type are required.")
    received = datetime.now(timezone.utc).isoformat()
    with _connect(path) as connection:
        cursor = connection.execute(
            "INSERT OR IGNORE INTO payment_events "
            "(event_id, provider, event_type, amount_minor, currency, status, received_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (str(event_id)[:200], str(provider)[:40], str(event_type)[:100],
             amount_minor, currency, status, received),
        )
        return cursor.rowcount == 1


def list_events(path=None, limit=50):
    with _connect(path) as connection:
        rows = connection.execute(
            "SELECT event_id, provider, event_type, amount_minor, currency, status, received_at "
            "FROM payment_events ORDER BY received_at DESC LIMIT ?",
            (max(1, min(int(limit), 500)),),
        ).fetchall()
    keys = ("event_id", "provider", "event_type", "amount_minor",
            "currency", "status", "received_at")
    return [dict(zip(keys, row)) for row in rows]


def totals(path=None, currency=None):
    query = (
        "SELECT COUNT(*), COALESCE(SUM(amount_minor), 0) FROM payment_events "
        "WHERE status = 'paid'"
    )
    params = ()
    if currency:
        query += " AND currency = ?"
        params = (currency,)
    with _connect(path) as connection:
        count, amount = connection.execute(query, params).fetchone()
    return {"paid_events": count, "amount_minor": amount}
