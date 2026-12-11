"""Admin analytics, search, audit immutability, maintenance and announcements."""
from app.db import transaction

from conftest import call, make_user, login_as


def test_overview_analytics(student, admin, super_admin):
    status, data = call("GET", "/api/admin/overview", admin["token"])
    assert status == 200
    counts = data["counts"]
    assert counts["total_users"] >= 1
    assert counts["successful_payments"] >= 0
    assert "ai_operations" in counts and "monthly_revenue_paise" in counts
    assert isinstance(data["revenue"], list) and isinstance(data["signups"], list)
    status, filtered = call("GET", "/api/admin/overview", super_admin["token"],
                            query="from=2020-01-01&to=2030-01-01")
    assert status == 200 and filtered["counts"]["total_users"] >= counts["total_users"]


def test_user_search_filters_and_export(student, admin):
    status, data = call("GET", "/api/admin/users", admin["token"], query=f"q={student['email']}")
    assert status == 200 and data["total"] >= 1
    assert all(student["email"] in u["email"] for u in data["users"])
    status, data = call("GET", "/api/admin/users", admin["token"], query="role=admin")
    assert status == 200 and all(u["role"] == "admin" for u in data["users"])
    status, data = call("GET", "/api/admin/users", admin["token"], query="limit=1&offset=0")
    assert status == 200 and len(data["users"]) == 1
    assert all("password_hash" not in u and "token" not in u for u in data["users"])


def test_audit_log_is_append_only(super_admin):
    assert call("PATCH", "/api/admin/audit", super_admin["token"], {})[0] == 404
    assert call("DELETE", "/api/admin/audit", super_admin["token"])[0] == 404
    assert call("POST", "/api/admin/audit", super_admin["token"], {})[0] == 404
    status, data = call("GET", "/api/admin/audit", super_admin["token"])
    assert status == 200 and isinstance(data["logs"], list)


def test_maintenance_mode_blocks_students_not_admins(student, admin, super_admin):
    call("PATCH", "/api/admin/config", super_admin["token"], {"maintenance_mode": "true"})
    assert call("GET", "/api/documents", student["token"])[0] == 503
    assert call("GET", "/api/admin/overview", admin["token"])[0] == 200
    assert call("GET", "/api/config/public")[0] == 200
    call("PATCH", "/api/admin/config", super_admin["token"], {"maintenance_mode": "false"})


def test_announcements(student, admin):
    status, _ = call("POST", "/api/admin/announcements", admin["token"],
                     {"title": "Maintenance window", "body": "Service may be slow tonight."})
    assert status == 201
    status, data = call("GET", "/api/admin/announcements", student["token"])
    assert status == 200 and data["announcements"][0]["title"] == "Maintenance window"
    assert call("POST", "/api/admin/announcements", student["token"], {"title": "x", "body": "y"})[0] == 403


def test_registration_toggle(student, super_admin):
    call("PATCH", "/api/admin/config", super_admin["token"], {"registration_enabled": "false"})
    status, data = call("POST", "/api/auth/register", body={
        "email": "blocked@example.com", "password": "password123", "full_name": "Blocked"})
    assert status == 403
    call("PATCH", "/api/admin/config", super_admin["token"], {"registration_enabled": "true"})


def test_bootstrap_cannot_be_triggered_publicly():
    assert call("POST", "/api/admin/bootstrap", body={"email": "a@b.com",
                "password": "password123"})[0] == 404
    uid = make_user("normal@example.com")
    token = login_as("normal@example.com")
    assert call("GET", "/api/auth/me", token)[1]["user"]["role"] == "student"
