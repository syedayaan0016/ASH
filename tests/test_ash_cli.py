"""Tests for the friendly ASH command line."""
import sys
from pathlib import Path
from unittest.mock import patch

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


def test_status_command_reports_counts(capsys):
    assert ash.main(["status"]) == 0
    output = capsys.readouterr().out
    assert "ASH" in output
    assert '"jobs"' in output
    assert '"divergences"' in output
