"""Payment order state store with an explicit, auditable state machine.

Only order metadata is stored; no card data, customer data or secrets.
Every transition is validated and recorded with timestamps.

Concurrency: transitions use ``BEGIN IMMEDIATE`` plus a conditional UPDATE
on the current status, so two concurrent webhook/callback workers cannot
both move the same order to ``paid`` (no duplicate credit grants).
"""
from __future__ import annotations

import contextlib

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parents[1] / "automation" / "state" / "payments.db"

STATES = {"created", "attempted", "paid", "failed", "cancelled", "expired"}

# Terminal states never leave their state. `failed` may be retried.
TRANSITIONS = {
    "created": {"attempted", "paid", "failed", "cancelled", "expired"},
    "attempted": {"paid", "failed", "cancelled", "expired"},
    "failed": {"attempted", "cancelled", "expired"},
    "paid": set(),
    "cancelled": set(),
    "expired": set(),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS payment_orders (
    order_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    amount_minor INTEGER NOT NULL,
    currency TEXT NOT NULL,
    receipt TEXT,
    status TEXT NOT NULL DEFAULT 'created',
    payment_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS payment_orders_receipt
    ON payment_orders(receipt) WHERE receipt IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS payment_orders_payment
    ON payment_orders(payment_id) WHERE payment_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS payment_order_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    from_status TEXT,
    to_status TEXT NOT NULL,
    detail TEXT,
    created_at TEXT NOT NULL
);
"""


def _now():
    return datetime.now(timezone.utc).isoformat()


@contextlib.contextmanager
def _db(path=None):
    """Commit and close the connection on every call."""
    connection = _connect(path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def db_path(path=None):
    if path is not None:
        return Path(path)
    override = os.getenv("ASH_PAYMENTS_DB")
    return Path(override) if override else DEFAULT_DB


def _connect(path=None):
    target = db_path(path)
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(target.parent, 0o700)
    if target.is_symlink():
        raise ValueError("Payment database path must not be a symlink.")
    connection = sqlite3.connect(str(target), timeout=10)
    os.chmod(target, 0o600)
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA)
    return connection


def create_order_record(order_id, provider, amount_minor, currency,
                        receipt=None, path=None):
    if not order_id or not provider:
        raise ValueError("order_id and provider are required.")
    if not isinstance(amount_minor, int) or amount_minor < 100:
        raise ValueError("amount_minor must be an integer of at least 100.")
    if not isinstance(currency, str) or len(currency.strip()) != 3:
        raise ValueError("currency must be a 3-letter code.")
    timestamp = _now()
    with _db(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        if receipt is not None:
            existing = connection.execute(
                "SELECT order_id FROM payment_orders WHERE receipt = ?", (receipt,),
            ).fetchone()
            if existing:
                return get_order(existing["order_id"], path=path)
        connection.execute(
            "INSERT INTO payment_orders "
            "(order_id, provider, amount_minor, currency, receipt, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 'created', ?, ?)",
            (order_id, provider, amount_minor, currency.strip().upper(), receipt,
             timestamp, timestamp),
        )
        connection.execute(
            "INSERT INTO payment_order_events (order_id, from_status, to_status, created_at) "
            "VALUES (?, NULL, 'created', ?)",
            (order_id, timestamp),
        )
    return get_order(order_id, path=path)


def get_order(order_id, path=None):
    with _db(path) as connection:
        row = connection.execute(
            "SELECT * FROM payment_orders WHERE order_id = ?", (order_id,),
        ).fetchone()
    return dict(row) if row else None


def find_by_receipt(receipt, path=None):
    """Return the order for an idempotency receipt, or None."""
    with _db(path) as connection:
        row = connection.execute(
            "SELECT * FROM payment_orders WHERE receipt = ?", (receipt,),
        ).fetchone()
    return dict(row) if row else None


def list_orders(limit=50, path=None):
    with _db(path) as connection:
        rows = connection.execute(
            "SELECT * FROM payment_orders ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 500)),),
        ).fetchall()
    return [dict(row) for row in rows]


def transition(order_id, to_status, payment_id=None, detail=None, path=None):
    """Atomically move an order to a new status, validating the transition.

    Returns the updated order. Raises ValueError on an illegal transition,
    when a payment id is already bound to a different order, or when a
    concurrent worker already moved the order.
    """
    if to_status not in STATES:
        raise ValueError(f"Unknown order status: {to_status}")
    with _db(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT * FROM payment_orders WHERE order_id = ?", (order_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Payment order not found.")
        current = row["status"]
        if to_status == current:
            return dict(row)
        if to_status not in TRANSITIONS[current]:
            raise ValueError(f"Illegal payment transition: {current} -> {to_status}")
        if payment_id is not None:
            existing = connection.execute(
                "SELECT order_id FROM payment_orders WHERE payment_id = ?", (payment_id,),
            ).fetchone()
            if existing and existing["order_id"] != order_id:
                raise ValueError("Payment id is already bound to another order.")
            if row["payment_id"] and row["payment_id"] != payment_id:
                raise ValueError("Order is already bound to a different payment.")
        timestamp = _now()
        cursor = connection.execute(
            "UPDATE payment_orders SET status = ?, "
            "payment_id = COALESCE(?, payment_id), updated_at = ? "
            "WHERE order_id = ? AND status = ?",
            (to_status, payment_id, timestamp, order_id, current),
        )
        if cursor.rowcount != 1:
            raise ValueError("Concurrent payment transition; retry after reading state.")
        connection.execute(
            "INSERT INTO payment_order_events "
            "(order_id, from_status, to_status, detail, created_at) VALUES (?, ?, ?, ?, ?)",
            (order_id, current, to_status, (detail or "")[:500], timestamp),
        )
    return get_order(order_id, path=path)


def confirm_paid(order_id, payment_id, amount_minor, currency,
                 detail="verified", path=None):
    """Grant payment only when order amount/currency match exactly.

    Returns the updated order. An already-paid order returns unchanged
    (idempotent replay), never a second credit.
    """
    with _db(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT * FROM payment_orders WHERE order_id = ?", (order_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Payment order not found.")
        if row["status"] == "paid":
            if row["payment_id"] and row["payment_id"] != payment_id:
                raise ValueError("Order is already bound to a different payment.")
            return dict(row)
        if row["status"] not in {"created", "attempted"}:
            raise ValueError(f"Cannot confirm payment from status {row['status']}.")
        if amount_minor is None or int(amount_minor) != int(row["amount_minor"]):
            raise ValueError("Payment amount does not match the order.")
        if not currency or str(currency).upper() != row["currency"]:
            raise ValueError("Payment currency does not match the order.")
        if payment_id is None:
            raise ValueError("payment_id is required.")
        existing = connection.execute(
            "SELECT order_id FROM payment_orders WHERE payment_id = ?", (payment_id,),
        ).fetchone()
        if existing and existing["order_id"] != order_id:
            raise ValueError("Payment id is already bound to another order.")
        timestamp = _now()
        cursor = connection.execute(
            "UPDATE payment_orders SET status = 'paid', payment_id = ?, updated_at = ? "
            "WHERE order_id = ? AND status = ?",
            (payment_id, timestamp, order_id, row["status"]),
        )
        if cursor.rowcount != 1:
            raise ValueError("Concurrent payment transition; retry after reading state.")
        connection.execute(
            "INSERT INTO payment_order_events "
            "(order_id, from_status, to_status, detail, created_at) "
            "VALUES (?, ?, 'paid', ?, ?)",
            (order_id, row["status"], detail[:500], timestamp),
        )
    return get_order(order_id, path=path)


def fail_order(order_id, payment_id=None, detail="payment failed", path=None):
    """Record a failed attempt. A later retry can move ``failed`` back to
    ``attempted``; this never marks a paid order as failed."""
    return transition(order_id, "failed", payment_id=payment_id, detail=detail, path=path)


def cancel_order(order_id, detail="cancelled by user", path=None):
    return transition(order_id, "cancelled", detail=detail, path=path)


def order_events(order_id, path=None):
    with _db(path) as connection:
        rows = connection.execute(
            "SELECT from_status, to_status, detail, created_at FROM payment_order_events "
            "WHERE order_id = ? ORDER BY id", (order_id,),
        ).fetchall()
    return [dict(row) for row in rows]
