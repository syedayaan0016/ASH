"""Tests for the friendly ASH command line."""
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ash
from core import __version__


def test_version_command(capsys):
    assert ash.main(["version"]) == 0
    assert __version__ in capsys.readouterr().out


def test_memory_command_is_forwarded(capsys):
    assert ash.main(["memory"]) == 0
    assert "Memory:" in capsys.readouterr().out


def test_demo_command_is_forwarded():
    with patch.object(ash.dev, "_run_demo") as mocked:
        assert ash.main(["demo"]) == 0
    mocked.assert_called_once_with()


def test_ui_command_starts_and_closes_server(monkeypatch):
    class FakeServer:
        server_port = 8765

        def serve_forever(self):
            self.served = True

        def server_close(self):
            self.closed = True

    fake = FakeServer()
    monkeypatch.setattr("ash_ui.server.create_server", lambda host, port: fake)

    assert ash.main(["ui", "--port", "9000"]) == 0
    assert fake.served is True
    assert fake.closed is True


def test_dev_ui_alias_starts_and_closes_server(monkeypatch, capsys):
    import dev

    class FakeServer:
        server_port = 9001

        def serve_forever(self):
            self.served = True

        def server_close(self):
            self.closed = True

    fake = FakeServer()
    monkeypatch.setattr("ash_ui.server.create_server", lambda host, port: fake)
    monkeypatch.setattr(sys, "argv", ["dev.py", "ui", "--host", "127.0.0.1", "--port", "9001"])

    dev.main()

    assert fake.served is True
    assert fake.closed is True
    assert "127.0.0.1:9001" in capsys.readouterr().out


def test_ui_daemon_status_contract(monkeypatch, capsys):
    import ash_ui.daemon as daemon

    monkeypatch.setattr(daemon, "daemon_status",
                        lambda host, port: {"status": "running", "pid": 12345,
                                            "url": f"http://{host}:{port}"})

    assert ash.main(["ui", "--status", "--port", "8765"]) == 0
    assert "running" in capsys.readouterr().out


def test_ui_daemon_rejects_port_zero(capsys):
    with pytest.raises(SystemExit) as raised:
        ash.main(["ui", "--daemon", "--port", "0"])
    assert raised.value.code == 2
    assert "fixed non-zero port" in capsys.readouterr().err


def test_status_command_reports_counts(capsys):
    assert ash.main(["status"]) == 0
    output = capsys.readouterr().out
    assert "ASH" in output
    assert '"jobs"' in output
    assert '"divergences"' in output


def test_ui_daemon_rejects_multiple_modes(capsys):
    with pytest.raises(SystemExit) as raised:
        ash.main(["ui", "--daemon", "--status", "--port", "8765"])
    assert raised.value.code == 2


def test_ui_instance_id_requires_daemon_child(capsys):
    with pytest.raises(SystemExit) as raised:
        ash.main(["ui", "--instance-id", "a" * 32])
    assert raised.value.code == 2


def test_ui_daemon_child_requires_instance_id(capsys):
    with pytest.raises(SystemExit) as raised:
        ash.main(["ui", "--daemon-child", "--port", "8765"])
    assert raised.value.code == 2


def test_ui_daemon_stop_dispatch(monkeypatch, capsys):
    import ash_ui.daemon as daemon

    monkeypatch.setattr(
        daemon, "stop_daemon",
        lambda host, port: {"status": "stopped", "pid": None},
    )
    assert ash.main(["ui", "--stop", "--host", "127.0.0.1", "--port", "8765"]) == 0
    assert "stopped" in capsys.readouterr().out


def test_ui_reports_busy_port_without_traceback(monkeypatch, capsys):
    def busy(host, port):
        raise OSError(98, "Address already in use")

    monkeypatch.setattr("ash_ui.server.create_server", busy)
    assert ash.main(["ui", "--port", "9000"]) == 2
    err = capsys.readouterr().err
    assert "could not start" in err.lower()
    assert "Address already in use" in err
    assert "Traceback" not in err


def test_ui_reports_invalid_bind_address(monkeypatch, capsys):
    def invalid(host, port):
        raise ValueError("ASH only binds to loopback")

    monkeypatch.setattr("ash_ui.server.create_server", invalid)
    assert ash.main(["ui", "--host", "0.0.0.0", "--port", "9000"]) == 2
    assert "ASH only binds to loopback" in capsys.readouterr().err
