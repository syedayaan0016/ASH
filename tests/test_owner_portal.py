"""Owner Portal P0 tests: loopback-only, authenticated, strictly read-only."""
import http.client
import json
import re
import threading
from urllib.parse import urlencode

import pytest

from owner_portal import server as portal
from payments import orders

TOKEN = "test-owner-token-0123456789"


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "payments.db"
    orders.create_order_record("order_p0_1", "razorpay", 5000, "INR", path=path)
    orders.create_order_record("order_p0_2", "razorpay", 2500, "INR", path=path)
    orders.confirm_paid("order_p0_1", "pay_p0_1", 5000, "INR", path=path)
    return path


@pytest.fixture
def running(db):
    httpd = portal.create_server("127.0.0.1", 0, owner_token=TOKEN, db_path=db)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.server_port
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


def request(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


def login(port, token=TOKEN):
    status, headers, _ = request(
        port, "POST", "/login", body=urlencode({"token": token}),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    cookie = headers.get("Set-Cookie", "")
    match = re.search(r"ash_owner_session=([^;]+)", cookie)
    return status, match.group(1) if match else ""


def test_requires_strong_owner_token(monkeypatch, tmp_path):
    monkeypatch.delenv("ASH_OWNER_TOKEN", raising=False)
    with pytest.raises(ValueError):
        portal.create_server("127.0.0.1", 0, db_path=tmp_path / "x.db")
    with pytest.raises(ValueError):
        portal.create_server("127.0.0.1", 0, owner_token="short",
                             db_path=tmp_path / "x.db")


def test_refuses_non_loopback_bind(db):
    with pytest.raises(ValueError):
        portal.create_server("0.0.0.0", 0, owner_token=TOKEN, db_path=db)


def test_unauthenticated_access_redirects_and_api_401(running):
    status, headers, _ = request(running, "GET", "/")
    assert status == 302
    assert headers["Location"] == "/login"
    status, _, body = request(running, "GET", "/api/summary")
    assert status == 401
    assert b"authentication required" in body


def test_wrong_token_rejected_no_cookie(running):
    status, cookie = login(running, token="wrong-token-value-123456")
    assert status == 302
    assert cookie == ""


def test_login_and_read_only_summary(running):
    status, cookie = login(running)
    assert status == 302
    assert cookie
    headers = {"Cookie": f"ash_owner_session={cookie}"}
    status, _, body = request(running, "GET", "/", headers=headers)
    assert status == 200
    assert b"Owner Portal" in body
    assert TOKEN.encode() not in body

    status, _, body = request(running, "GET", "/api/summary", headers=headers)
    assert status == 200
    data = json.loads(body)
    by_status = {row["status"]: row["count"] for row in data["orders_by_status"]}
    assert by_status == {"created": 1, "paid": 1}
    assert data["paid_totals"] == [
        {"currency": "INR", "amount_minor_sum": 5000}
    ]
    assert TOKEN.encode() not in body


def test_orders_page_filter_and_no_writes(running, db):
    _, cookie = login(running)
    headers = {"Cookie": f"ash_owner_session={cookie}"}
    status, _, body = request(running, "GET", "/orders?status=paid",
                              headers=headers)
    assert status == 200
    assert b"order_p0_1" in body
    assert b"order_p0_2" not in body
    # Business data untouched by portal reads.
    assert orders.get_order("order_p0_1", path=db)["status"] == "paid"
    assert orders.get_order("order_p0_2", path=db)["status"] == "created"


def test_write_methods_rejected(running):
    _, cookie = login(running)
    headers = {"Cookie": f"ash_owner_session={cookie}"}
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        status, _, _ = request(running, method, "/orders", headers=headers)
        assert status == 405, method


def test_logout_invalidates_session(running):
    _, cookie = login(running)
    headers = {"Cookie": f"ash_owner_session={cookie}"}
    status, _, _ = request(running, "POST", "/logout", headers=headers)
    assert status == 302
    status, _, _ = request(running, "GET", "/api/summary", headers=headers)
    assert status == 401


def test_login_is_rate_limited_after_repeated_failures(running):
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    for _ in range(portal.LOGIN_MAX_ATTEMPTS):
        status, _, _ = request(running, "POST", "/login",
                              body=urlencode({"token": "wrong"}), headers=form)
        assert status == 302
    status, _, body = request(running, "POST", "/login",
                             body=urlencode({"token": TOKEN}), headers=form)
    assert status == 429
    assert b"Too many attempts" in body


def test_cross_site_post_is_rejected(running):
    status, _, _ = request(
        running, "POST", "/login", body=urlencode({"token": TOKEN}),
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "Origin": "http://evil.example"},
    )
    assert status == 403


def test_https_tunnel_origin_is_accepted(running):
    status, headers, _ = request(
        running, "POST", "/login", body=urlencode({"token": TOKEN}),
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "Origin": "https://ash.example.com",
                 "Host": "ash.example.com"},
    )
    assert status == 302
    assert "ash_owner_session=" in headers.get("Set-Cookie", "")
