"""P1 daemon lifecycle unit and control-route tests."""
from __future__ import annotations

import http.client
import json
import os
import secrets
import stat
import sys
import threading

import pytest

from ash_ui import daemon
from ash_ui import server as ash_ui_server

INSTANCE_ID = secrets.token_hex(16)
CONTROL_TOKEN = "A" * 43


def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    os.chmod(home, 0o700)
    monkeypatch.setenv("HOME", str(home))
    return home


def make_record(runtime_fd, state="starting", host="127.0.0.1", port=18923):
    runtime_info = os.fstat(runtime_fd)
    parent = daemon.process_identity(os.getpid())
    return {
        "schema": daemon.SCHEMA,
        "runtime_dev": runtime_info.st_dev,
        "runtime_ino": runtime_info.st_ino,
        "instance_id": secrets.token_hex(16),
        "state": state,
        "host": host,
        "port": int(port),
        "control_token": secrets.token_urlsafe(32),
        "parent": parent,
        "child": None,
        "child_command": [
            sys.executable, "ash.py", "ui", "--host", host,
            "--port", str(int(port)), "--daemon-child",
        ],
    }


def test_runtime_dir_is_created_under_home(tmp_path, monkeypatch):
    home = fake_home(tmp_path, monkeypatch)
    runtime = home / "ash-runtime"
    monkeypatch.setenv("ASH_RUNTIME_DIR", str(runtime))
    fd = daemon.open_runtime_dir()
    try:
        info = os.fstat(fd)
        assert stat.S_ISDIR(info.st_mode)
        assert stat.S_IMODE(info.st_mode) == 0o700
        assert info.st_uid == os.geteuid()
        assert daemon.read_state(fd) is None
    finally:
        os.close(fd)


def test_runtime_dir_outside_home_is_rejected(tmp_path, monkeypatch):
    fake_home(tmp_path, monkeypatch)
    monkeypatch.setenv("ASH_RUNTIME_DIR", str(tmp_path / "elsewhere"))
    with pytest.raises(daemon.DaemonError, match="child of"):
        daemon.open_runtime_dir()


def test_runtime_dir_relative_path_is_rejected(tmp_path, monkeypatch):
    home = fake_home(tmp_path, monkeypatch)
    monkeypatch.setenv("ASH_RUNTIME_DIR", "relative/path")
    with pytest.raises(daemon.DaemonError, match="absolute"):
        daemon.open_runtime_dir()


def test_state_write_read_and_cas(tmp_path, monkeypatch):
    home = fake_home(tmp_path, monkeypatch)
    monkeypatch.setenv("ASH_RUNTIME_DIR", str(home / "ash-runtime"))
    fd = daemon.open_runtime_dir()
    try:
        record = make_record(fd)
        with daemon.locked_runtime(fd):
            daemon.write_state(fd, record)
            loaded = daemon.read_state(fd)
            assert loaded == record
            updated = dict(record)
            updated["state"] = "child-starting"
            updated["child"] = {"pid": 4242, "boot_id": daemon._boot_id(),
                                 "start_ticks": "1", "command": record["child_command"]}
            with pytest.raises(daemon.DaemonError):
                daemon.compare_and_swap_state(fd, updated, updated)
            daemon.compare_and_swap_state(fd, record, updated)
            loaded = daemon.read_state(fd)
            assert loaded is not None
            assert loaded["state"] == "child-starting"
            daemon.compare_and_swap_state(
                fd, loaded, {**loaded, "state": "running"})
    finally:
        os.close(fd)


def test_state_schema_is_validated(tmp_path, monkeypatch):
    home = fake_home(tmp_path, monkeypatch)
    monkeypatch.setenv("ASH_RUNTIME_DIR", str(home / "ash-runtime"))
    fd = daemon.open_runtime_dir()
    try:
        with daemon.locked_runtime(fd):
            daemon.write_state(fd, make_record(fd))
            broken = daemon.read_state(fd)
            broken["schema"] = "wrong"
            daemon.write_state(fd, broken)
        with pytest.raises(daemon.DaemonError):
            daemon.read_state(fd)
    finally:
        os.close(fd)


def daemon_control_server():
    httpd = ash_ui_server.create_server(
        "127.0.0.1", 0, instance_id=INSTANCE_ID, control_token=CONTROL_TOKEN)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd


def control_request(port, method, path, headers=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        payload = response.read()
        return response.status, payload
    finally:
        conn.close()


def test_control_health_requires_token():
    httpd = daemon_control_server()
    port = httpd.server_port
    try:
        status, payload = control_request(port, "GET", "/api/server/health")
        assert status == 401
        status, payload = control_request(
            port, "GET", "/api/server/health",
            headers={"X-ASH-Server-Control": "B" * 43})
        assert status == 401
        status, payload = control_request(
            port, "GET", "/api/server/health",
            headers={"X-ASH-Server-Control": CONTROL_TOKEN})
        assert status == 200
        data = json.loads(payload)
        assert data["instance_id"] == INSTANCE_ID
        assert data["state"] == "running"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_control_health_rejects_cross_origin():
    httpd = daemon_control_server()
    port = httpd.server_port
    try:
        status, payload = control_request(
            port, "GET", "/api/server/health",
            headers={"X-ASH-Server-Control": CONTROL_TOKEN,
                     "Origin": "null"})
        assert status == 403
        status, payload = control_request(
            port, "GET", "/api/server/health",
            headers={"X-ASH-Server-Control": CONTROL_TOKEN,
                     "Origin": "http://evil.example"})
        assert status == 403
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_control_shutdown_rejects_wrong_instance():
    httpd = daemon_control_server()
    port = httpd.server_port
    try:
        body = json.dumps({"instance_id": "c" * 32})
        run = control_request(
            port, "POST", "/api/server/shutdown",
            headers={"Content-Type": "application/json",
                     "X-ASH-Server-Control": CONTROL_TOKEN},
            body=body)
        assert run[0] == 409
        status, payload = control_request(
            port, "GET", "/api/server/health",
            headers={"X-ASH-Server-Control": CONTROL_TOKEN})
        assert status == 200
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_control_shutdown_accepts_instance():
    httpd = daemon_control_server()
    port = httpd.server_port
    try:
        body = json.dumps({"instance_id": INSTANCE_ID})
        status, payload = control_request(
            port, "POST", "/api/server/shutdown",
            headers={"Content-Type": "application/json",
                     "X-ASH-Server-Control": CONTROL_TOKEN},
            body=body)
        assert status == 202
        data = json.loads(payload)
        assert data == {"instance_id": INSTANCE_ID, "state": "stopping"}
        httpd.shutdown()
        httpd.server_close()
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_control_token_format_is_enforced():
    httpd = daemon_control_server()
    port = httpd.server_port
    try:
        for bad in ("A" * 42, "A" * 44, "A" * 42 + "!"):
            status, _ = control_request(
                port, "GET", "/api/server/health",
                headers={"X-ASH-Server-Control": bad})
            assert status == 401
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_control_health_rejects_wrong_host():
    httpd = daemon_control_server()
    port = httpd.server_port
    try:
        status, payload = control_request(
            port, "GET", "/api/server/health",
            headers={"X-ASH-Server-Control": CONTROL_TOKEN,
                     "Host": "rebind.example:1"})
        assert status == 403
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_runtime_dir_rejects_wrong_lock_mode_and_state_link_count(
        tmp_path, monkeypatch):
    home = fake_home(tmp_path, monkeypatch)
    monkeypatch.setenv("ASH_RUNTIME_DIR", str(home / "ash-runtime"))
    fd = daemon.open_runtime_dir()
    try:
        runtime_path = os.path.join(os.fspath(home), "ash-runtime")
        lock_path = os.path.join(runtime_path, daemon.LOCK_NAME)
        bad_lock = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_CLOEXEC, 0o644)
        os.close(bad_lock)
        os.chmod(lock_path, 0o644)
        with pytest.raises(daemon.DaemonError):
            with daemon.locked_runtime(fd):
                pass
        os.unlink(lock_path)
        record = make_record(fd)
        with daemon.locked_runtime(fd):
            daemon.write_state(fd, record)
            assert not any(
                name.startswith(".server-state-") and name.endswith(".tmp")
                for name in os.listdir(runtime_path))
        state_path = os.path.join(runtime_path, daemon.STATE_NAME)
        os.unlink(state_path)
        state_fd = os.open(state_path, os.O_WRONLY | os.O_CREAT | os.O_CLOEXEC, 0o644)
        os.close(state_fd)
        os.chmod(state_path, 0o644)
        with pytest.raises(daemon.DaemonError):
            daemon.read_state(fd)
    finally:
        os.close(fd)
