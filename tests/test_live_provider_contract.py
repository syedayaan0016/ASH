"""Opt-in live provider contract tests (skipped by default).

The normal suite is fully offline and hermetic. These tests make real calls
only when the operator explicitly opts in and a provider key is configured:

    ASH_LIVE_TESTS=1 GEMINI_API_KEY=... python -m pytest -q tests/test_live_provider_contract.py

They validate the real provider contract (auth, request shape, response
parsing, router selection) that mocks cannot guarantee.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import providers.llm as pl

pytestmark = pytest.mark.skipif(
    os.getenv("ASH_LIVE_TESTS") != "1",
    reason="live provider tests are opt-in (set ASH_LIVE_TESTS=1)",
)


def test_at_least_one_provider_is_available():
    assert pl.available_providers(), "no provider configured for a live call"


def test_single_turn_roundtrip():
    # 256 leaves room for hidden reasoning: on reasoning models (e.g.
    # gpt-oss on Groq) a 16-token budget can be consumed before any visible
    # content, which is an upstream empty response, not a parsing bug.
    reply = pl.chat(
        [{"role": "user", "content": "Reply with exactly the text ASH_OK"}],
        max_tokens=256,
        timeout=60,
    )
    assert isinstance(reply, str) and reply.strip()
    assert "ASH_OK" in reply


def test_provider_status_reports_health_fields():
    status = pl.provider_status()
    assert isinstance(status, dict) and status
    for name, entry in status.items():
        assert {"available", "in_cooldown", "cooldown_remaining",
                "privacy", "quota"} <= set(entry), name
