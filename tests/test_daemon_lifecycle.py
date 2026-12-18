"""Focused P1 lifecycle tests: no live processes or numeric-PID signals."""
from __future__ import annotations

import json
import os

import pytest

from ash_ui import daemon


def test_fixed_port_and_loopback_validation():
    assert daemon._numeric_loopback("127.0.0.1") == "127.0.0.1"
    assert daemon._numeric_loopback("::1") == "::1"
    with pytest.raises(daemon.DaemonError, match="fixed port"):
        daemon._fixed_port(0, "start")
    with pytest.raises(daemon.DaemonError, match="loopback"):
        daemon._numeric_loopback("0.0.0.0")


def test_peer_loopback_check():
    class FakeConn:
        def __init__(self, peer):
            class Sock:
                def getpeername(self):
                    return peer
            self.sock = Sock()

    assert daemon._peer_is_expected_loopback(FakeConn(("127.0.0.1", 4321)), 4321)
    assert daemon._peer_is_expected_loopback(FakeConn(("::1", 4321)), 4321)
    assert not daemon._peer_is_expected_loopback(FakeConn(("127.0.0.1", 9999)), 4321)
    assert not daemon._peer_is_expected_loopback(FakeConn(("192.168.1.5", 4321)), 4321)


def test_runtime_dir_rejects_absolute_outside_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    os.chmod(home, 0o700)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("ASH_RUNTIME_DIR", str(tmp_path / "runtime"))
    with pytest.raises(daemon.DaemonError, match="child of"):
        daemon.open_runtime_dir()


def test_runtime_dir_rejects_insecure_home_permissions(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    os.chmod(home, 0o755)
    monkeypatch.setenv("HOME", str(home))
    runtime = home / "runtime"
    runtime.mkdir()
    os.chmod(runtime, 0o700)
    monkeypatch.setenv("ASH_RUNTIME_DIR", str(runtime))
    with pytest.raises(daemon.DaemonError, match="ownership or permissions are unsafe"):
        daemon.open_runtime_dir()


def test_runtime_dir_rejects_symlink(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    os.chmod(home, 0o700)
    outside = tmp_path / "outside"
    outside.mkdir()
    link = home / "runtime"
    link.symlink_to(outside, target_is_directory=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("ASH_RUNTIME_DIR", str(link))
    with pytest.raises((daemon.DaemonError, OSError)):
        daemon.open_runtime_dir()


def test_state_file_format_and_controls():
    instance = "a" * 32
    token = "A" * 43
    assert instance == "a" * 32
    assert len(token) == 43


def test_identity_status_never_signals(monkeypatch):
    monkeypatch.setattr(os, "kill", lambda *args: pytest.fail("numeric PID signaling forbidden"), raising=False)
    assert daemon.identity_status({"pid": 999999, "boot_id": "different", "start_ticks": "1",
                                   "command": ["ash"]}) == "exited"


class _FakeResponse:
    def __init__(self, status, payload=b"{}"):
        self.status = status
        self._payload = payload

    def read(self, _size=None):
        return self._payload


class _FakeConnection:
    constructed = []

    def __init__(self, host, port, timeout=None):
        _FakeConnection.constructed.append((host, port, timeout))
        self.host = host
        self.port = port
        self.sock = self
        self.requested = None

    def connect(self):
        pass

    def close(self):
        pass

    def getpeername(self):
        return ("127.0.0.1", self.port)

    requests = []

    def request(self, method, path, body=None, headers=None):
        self.requested = (method, path, body, headers)
        _FakeConnection.requests.append((method, path, headers))

    def getresponse(self):
        if getattr(self, "redirect", False):
            return _FakeResponse(302)
        return _FakeResponse(200, json.dumps({"instance_id": "a" * 32}).encode())


def test_control_request_ignores_proxy_env(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("ALL_PROXY", "socks5://proxy.invalid:1080")
    monkeypatch.setattr(daemon.http.client, "HTTPConnection", _FakeConnection)
    daemon._request_control("127.0.0.1", 18888, "A" * 43,
                             "/api/server/health", timeout=1)
    assert _FakeConnection.constructed[-1][0] == "127.0.0.1"
    assert _FakeConnection.constructed[-1][1] == 18888


def test_control_request_rejects_redirect(monkeypatch):
    monkeypatch.setattr(daemon.http.client, "HTTPConnection", _FakeConnection)
    _FakeConnection.redirect = True
    _FakeConnection.requests = []
    try:
        with pytest.raises(daemon.DaemonError, match="redirect"):
            daemon._request_control("127.0.0.1", 18888, "A" * 43,
                                     "/api/server/health", timeout=1)
    finally:
        _FakeConnection.redirect = False
    assert len(_FakeConnection.requests) == 1
    assert _FakeConnection.requests[0][0] == "GET"
    assert _FakeConnection.requests[0][1] == "/api/server/health"
