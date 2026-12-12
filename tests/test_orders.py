"""Order state machine and duplicate-credit protection tests."""
import threading

import pytest

from payments import orders


@pytest.fixture(autouse=True)
def _db(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_PAYMENTS_DB", str(tmp_path / "orders.db"))


def _order(order_id="order_1", amount=5000):
    return orders.create_order_record(
        order_id, "razorpay", amount, "INR", receipt="receipt_" + order_id,
    )


def test_create_and_read_order():
    order = _order()
    assert order["status"] == "created"
    assert orders.get_order("order_1") == order
    assert orders.find_by_receipt("receipt_order_1")["order_id"] == "order_1"
    assert orders.list_orders()[0]["order_id"] == "order_1"


def test_create_order_is_idempotent_on_receipt():
    first = _order()
    second = orders.create_order_record(
        "order_2", "razorpay", 5000, "INR", receipt="receipt_order_1",
    )
    assert second["order_id"] == first["order_id"]


def test_illegal_transitions_are_rejected():
    _order()
    orders.confirm_paid("order_1", "pay_1", 5000, "INR")
    with pytest.raises(ValueError):
        orders.transition("order_1", "failed")
    with pytest.raises(ValueError):
        orders.cancel_order("order_1")


def test_retry_after_failure():
    _order()
    orders.fail_order("order_1", detail="card declined")
    orders.transition("order_1", "attempted")
    paid = orders.confirm_paid("order_1", "pay_1", 5000, "INR")
    assert paid["status"] == "paid"
    assert [event["to_status"] for event in orders.order_events("order_1")] == [
        "created", "failed", "attempted", "paid",
    ]


def test_amount_and_currency_mismatch_block_credit():
    _order()
    with pytest.raises(ValueError, match="amount"):
        orders.confirm_paid("order_1", "pay_1", 1000, "INR")
    with pytest.raises(ValueError, match="currency"):
        orders.confirm_paid("order_1", "pay_1", 5000, "USD")
    assert orders.get_order("order_1")["status"] == "created"


def test_duplicate_payment_id_cannot_credit_two_orders():
    _order("order_1")
    _order("order_2")
    orders.confirm_paid("order_1", "pay_shared", 5000, "INR")
    with pytest.raises(ValueError, match="already bound"):
        orders.confirm_paid("order_2", "pay_shared", 5000, "INR")
    assert orders.get_order("order_2")["status"] == "created"


def test_replay_is_idempotent():
    _order()
    first = orders.confirm_paid("order_1", "pay_1", 5000, "INR")
    replay = orders.confirm_paid("order_1", "pay_1", 5000, "INR")
    assert first == replay
    assert len(orders.order_events("order_1")) == 2  # created + paid


def test_concurrent_confirmation_credits_once():
    _order()
    results = []
    errors = []

    def worker():
        try:
            results.append(orders.confirm_paid("order_1", "pay_1", 5000, "INR"))
        except ValueError as error:
            errors.append(str(error))

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert len(results) + len(errors) == 6
    assert orders.get_order("order_1")["status"] == "paid"
    paid_events = [
        event for event in orders.order_events("order_1")
        if event["to_status"] == "paid"
    ]
    assert len(paid_events) == 1
