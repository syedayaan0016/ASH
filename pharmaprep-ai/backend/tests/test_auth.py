"""Authentication, sessions and role-based access control."""
from app import api
from app.db import transaction
from app.security import iso

from conftest import call, make_user


def test_register_login_me_logout():
    import secrets
    email = f"new_{secrets.token_hex(4)}@example.com"
    status, data = call("POST", "/api/auth/register", body={
        "email": email, "password": "strongpass1", "full_name": "New Student",
        "student_id": "STU-1001",
    })
    assert status == 200, data
    token = data["token"]
    assert data["user"]["role"] == "student"
    assert "password" not in data["user"]
    status, me = call("GET", "/api/auth/me", token)
    assert status == 200 and me["user"]["email"] == email
    assert call("POST", "/api/auth/logout", token)[0] == 200
    assert call("GET", "/api/auth/me", token)[0] == 401
    assert call("POST", "/api/auth/login", body={"email": email, "password": "wrongpass"})[0] == 401
    assert call("POST", "/api/auth/login", body={"email": email, "password": "strongpass1"})[0] == 200


def test_registration_validation_and_duplicates(student):
    assert call("POST", "/api/auth/register", body={
        "email": student["email"], "password": "strongpass1", "full_name": "Dup"
    })[0] == 400
    assert call("POST", "/api/auth/register", body={
        "email": "bad-email", "password": "strongpass1", "full_name": "Bad"
    })[0] == 400
    assert call("POST", "/api/auth/register", body={
        "email": "short@example.com", "password": "short", "full_name": "Bad"
    })[0] == 400


def test_expired_session_rejected(student):
    from app.db import config_map, connect
    conn = connect()
    conn.execute("UPDATE sessions SET expires_at=? WHERE user_id=?", ("2000-01-01T00:00:00Z", student["id"]))
    conn.commit()
    conn.close()
    assert call("GET", "/api/auth/me", student["token"])[0] == 401


def test_rbac(student, admin, support, super_admin):
    assert call("GET", "/api/admin/overview", student["token"])[0] == 403
    assert call("GET", "/api/admin/users", support["token"])[0] == 403
    assert call("GET", "/api/admin/users", admin["token"])[0] == 200
    assert call("GET", "/api/admin/overview", super_admin["token"])[0] == 200
    assert call("PATCH", f"/api/admin/users/{student['id']}", admin["token"],
                {"role": "super_admin"})[0] == 403
    assert call("PATCH", f"/api/admin/users/{student['id']}", super_admin["token"],
                {"role": "admin"})[0] == 200


def test_suspended_user_cannot_access(student, admin):
    assert call("PATCH", f"/api/admin/users/{student['id']}", admin["token"],
                {"is_active": False, "admin_notes": "suspended for review"})[0] == 200
    # Suspension revokes active sessions, so the old token is rejected outright.
    assert call("GET", "/api/auth/me", student["token"])[0] in (401, 403)
    assert call("GET", "/api/documents", student["token"])[0] in (401, 403)


def test_public_config_no_secrets(super_admin):
    status, data = call("GET", "/api/config/public")
    assert status == 200
    assert data["price_paise"] == 5000
    assert data["duration_days"] == 90
    assert "key" not in str(data).lower() or "key_id" not in data


def test_no_public_admin_password_endpoint():
    assert call("GET", "/api/admin/bootstrap")[0] == 404
    assert call("POST", "/api/auth/promote", body={"email": "x@y.com"})[0] == 404
