"""Test environment: isolated SQLite DB, deterministic secrets."""
import base64
import json
import os
import secrets
import tempfile

DATA = tempfile.mkdtemp(prefix="pharmaprep-tests-")
os.environ["PP_DATA_DIR"] = DATA
os.environ["PP_DB_PATH"] = os.path.join(DATA, "test.db")
os.environ["APP_SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["SANDBOX_WEBHOOK_SECRET"] = "test-sandbox-secret"

import pytest  # noqa: E402

from app import api  # noqa: E402
from app.db import init_db, transaction  # noqa: E402
from app.security import hash_password, iso  # noqa: E402

init_db()


def call(method, path, token=None, body=None, query="", headers=None):
    headers = dict(headers or {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if isinstance(body, bytes):
        payload = body
    elif body is not None:
        payload = json.dumps(body).encode()
    else:
        payload = b""
    response = api.handle(method, path, headers, payload, query)
    data = response.data if response.raw is None else response.raw
    return response.status, data


def make_user(email, role="student", active=True):
    uid = "usr_" + secrets.token_hex(8)
    with transaction() as conn:
        conn.execute(
            """INSERT INTO users(id,email,password_hash,full_name,student_id,role,is_active,created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (uid, email, hash_password("password123"), email.split("@")[0], "STU-" + uid[-6:],
             role, int(active), iso()),
        )
    return uid


def login_as(email):
    status, data = call("POST", "/api/auth/login", body={"email": email, "password": "password123"})
    assert status == 200, data
    return data["token"]


@pytest.fixture
def student():
    email = f"student_{secrets.token_hex(4)}@example.com"
    return {"id": make_user(email), "email": email, "token": login_as(email)}


@pytest.fixture
def other_student():
    email = f"other_{secrets.token_hex(4)}@example.com"
    return {"id": make_user(email), "email": email, "token": login_as(email)}


@pytest.fixture
def admin():
    email = f"admin_{secrets.token_hex(4)}@example.com"
    return {"id": make_user(email, "admin"), "email": email, "token": login_as(email)}


@pytest.fixture
def support():
    email = f"support_{secrets.token_hex(4)}@example.com"
    return {"id": make_user(email, "support_admin"), "email": email, "token": login_as(email)}


@pytest.fixture
def super_admin():
    email = f"owner_{secrets.token_hex(4)}@example.com"
    return {"id": make_user(email, "super_admin"), "email": email, "token": login_as(email)}


@pytest.fixture
def text_file():
    content = (
        "Unit III — Autonomic Pharmacology\n"
        "1. Define acetylcholine. [2 marks]\n"
        " muscarinic and nicotinic receptors are involved.\n"
        "2. Explain the mechanism of action of atropine. [5 marks]\n"
        "3. Differentiate between adrenaline and noradrenaline. [10 marks]\n"
        "4. Fill in the blank: ___ is the precursor of serotonin.\n"
        "5. Which of the following is a beta blocker? (a) Propranolol (b) Atropine (c) Adrenaline (d) GABA\n"
    )
    return {
        "filename": "unit3_notes.txt",
        "mime": "text/plain",
        "content_base64": base64.b64encode(content.encode()).decode(),
        "title": "Autonomic Pharmacology",
        "subject": "Pharmacology",
    }
