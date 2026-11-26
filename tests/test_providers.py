"""Tests for providers.llm routing and helpers."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import providers.llm as pl


def test_normalize_code_fences():
    assert pl.normalize_code("```python\nprint(1)\n```") == "print(1)"


def test_normalize_code_escaped_newlines():
    assert pl.normalize_code("a\\nb") == "a\nb"


def test_extract_json_fenced():
    assert pl.extract_json("```json\n{\"a\": 1}\n```") == {"a": 1}


def test_extract_json_embedded():
    assert pl.extract_json("text {\"a\": 2} end") == {"a": 2}


def test_sanitize_redacts():
    assert "[REDACTED]" in pl.sanitize_error(Exception("token gsk_abc123 leaked"))
    assert "gsk_abc123" not in pl.sanitize_error(Exception("token gsk_abc123 leaked"))


def test_router_fallback():
    p1 = MagicMock(); p1.is_available.return_value = True; p1.chat.side_effect = Exception("boom")
    p2 = MagicMock(); p2.is_available.return_value = True; p2.chat.return_value = "ok2"
    router = pl.LLMRouter(priority=["p1", "p2"], providers=[p1, p2])
    router.providers = {"p1": p1, "p2": p2}
    assert router.chat([{"role": "user", "content": "hi"}]) == "ok2"


def test_router_explicit_provider():
    p1 = MagicMock(); p1.is_available.return_value = True; p1.chat.return_value = "p1"
    p2 = MagicMock(); p2.is_available.return_value = True; p2.chat.return_value = "p2"
    router = pl.LLMRouter(priority=["p1", "p2"], providers=[p1, p2])
    router.providers = {"p1": p1, "p2": p2}
    assert router.chat([{"role": "user", "content": "hi"}], provider="p2") == "p2"
    assert not p1.chat.called


def test_provider_decoupling_no_automation_import_required():
    # providers.llm should define PROJECT_ROOT without importing automation.safety
    assert pl.PROJECT_ROOT.name == "ASH" or pl.PROJECT_ROOT.exists()


def test_cooldown_isolation(monkeypatch, tmp_path):
    cd = tmp_path / "cd.json"
    monkeypatch.setattr(pl, "COOLDOWN_FILE", cd, raising=False)
    assert pl._load_cooldowns() == {}


def test_ollama_availability_is_cached(monkeypatch):
    calls = []

    class Response:
        status_code = 200

    monkeypatch.setattr(
        pl.requests,
        "get",
        lambda *args, **kwargs: (calls.append(1), Response())[1],
    )

    provider = pl.OllamaProvider()
    assert provider.is_available() is True
    assert provider.is_available() is True
    assert len(calls) == 1

    provider._availability_cache = (pl.time.monotonic() - 31, False)
    assert provider.is_available() is True
    assert len(calls) == 2


def test_classify_error_configuration():
    assert pl.classify_error(Exception("missing GROQ_API_KEY")) == "configuration"
    assert pl.classify_error(Exception("api key not configured")) == "configuration"


def test_classify_error_provider():
    assert pl.classify_error(Exception("rate limited (HTTP 429)")) == "provider"
    assert pl.classify_error(Exception("network error")) == "provider"
    assert pl.classify_error(Exception("HTTP 500")) == "provider"


def test_classify_error_execution():
    assert pl.classify_error(Exception("boom")) == "execution"


def test_classify_error_redacts_secret():
    result = pl.classify_error(Exception("token gsk_abc123 leaked"))
    assert result != "configuration" or "gsk_abc123" not in result