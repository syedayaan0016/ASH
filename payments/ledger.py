"""Idempotent, privacy-minimal payment event ledger (SQLite, stdlib only).

Only routing/billing metadata is stored: provider, event id, order id,
payment id, event type, amount, currency and status. Raw webhook payloads,
customer details and any card data are deliberately never persisted.

Duplicate protection is twofold: an event id can be recorded once, and a
payment id can be recorded once per provider. Schema additions are additive;
older databases are migrated on open without deleting rows.
"""
from __future__ import annotations

import contextlib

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
    received_at TEXT NOT NULL,
    order_id TEXT,
    payment_id TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS payment_events_payment
    ON payment_events(provider, payment_id) WHERE payment_id IS NOT NULL;
"""


@contextlib.contextmanager
def _db(path=None):
    """Commit and close the connection on every call."""
    connection = _connect(path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def ledger_path(path=None):
    if path is not None:
        return Path(path)
    override = os.getenv("ASH_PAYMENTS_DB")
    return Path(override) if override else DEFAULT_DB


def _migrate(connection):
    columns = {
        row[1] for row in connection.execute("PRAGMA table_info(payment_events)").fetchall()
    }
    for column in ("order_id", "payment_id"):
        if column not in columns:
            try:
                connection.execute(f"ALTER TABLE payment_events ADD COLUMN {column} TEXT")
            except sqlite3.OperationalError as error:
                # Another worker may have migrated concurrently.
                if "duplicate column name" not in str(error).lower():
                    raise
    connection.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS payment_events_payment "
        "ON payment_events(provider, payment_id) WHERE payment_id IS NOT NULL"
    )


def _connect(path=None):
    target = ledger_path(path)
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(target.parent, 0o700)
    if target.is_symlink():
        raise ValueError("Payment ledger path must not be a symlink.")
    connection = sqlite3.connect(str(target), timeout=10)
    os.chmod(target, 0o600)
    connection.execute("CREATE TABLE IF NOT EXISTS payment_events ("
                       "event_id TEXT PRIMARY KEY, provider TEXT NOT NULL, "
                       "event_type TEXT NOT NULL, amount_minor INTEGER, "
                       "currency TEXT, status TEXT, received_at TEXT NOT NULL)")
    _migrate(connection)
    return connection


def record_event(event_id, provider, event_type, amount_minor=None,
                 currency=None, status=None, path=None, *, order_id=None,
                 payment_id=None):
    """Record an event once. Returns True when inserted, False on replay."""
    if not event_id or not provider or not event_type:
        raise ValueError("event_id, provider and event_type are required.")
    received = datetime.now(timezone.utc).isoformat()
    with _db(path) as connection:
        if payment_id:
            duplicate = connection.execute(
                "SELECT 1 FROM payment_events WHERE provider = ? AND payment_id = ?",
                (provider, payment_id),
            ).fetchone()
            if duplicate:
                return False
        cursor = connection.execute(
            "INSERT OR IGNORE INTO payment_events "
            "(event_id, provider, event_type, amount_minor, currency, status, "
            "received_at, order_id, payment_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (str(event_id)[:200], str(provider)[:40], str(event_type)[:100],
             amount_minor, currency, status, received,
             str(order_id)[:200] if order_id else None,
             str(payment_id)[:200] if payment_id else None),
        )
        return cursor.rowcount == 1


def list_events(path=None, limit=50):
    with _db(path) as connection:
        rows = connection.execute(
            "SELECT event_id, provider, event_type, amount_minor, currency, status, "
            "received_at, order_id, payment_id FROM payment_events "
            "ORDER BY received_at DESC LIMIT ?",
            (max(1, min(int(limit), 500)),),
        ).fetchall()
    keys = ("event_id", "provider", "event_type", "amount_minor", "currency",
            "status", "received_at", "order_id", "payment_id")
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
    with _db(path) as connection:
        count, amount = connection.execute(query, params).fetchone()
    return {"paid_events": count, "amount_minor": amount}
