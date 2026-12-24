"""Actual token usage tracking.

Wraps ASH's existing persistent quota store (``providers.quota``) to record
actual input/output/cached tokens per provider per request, and to expose
usage/cost snapshots for the developer dashboard.

No network calls: reads/writes the local quota file with the existing file
locking and atomic writes.
"""

from __future__ import annotations

import logging

from providers.quota import get_quota_manager

logger = logging.getLogger("ash.token_optimizer.tracker")


class TokenUsageTracker:
    """Records and queries actual token usage from the persistent quota store."""

    def __init__(self, quota_manager=None):
        self._manager = quota_manager or get_quota_manager()

    def record(self, provider_id, input_tokens=None, output_tokens=None,
               cached_input_tokens=None, status="success"):
        """Record actual usage for one provider call."""
        try:
            return self._manager.record_request(
                provider_id,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cached_input_tokens=cached_input_tokens,
                status=status,
            )
        except Exception as error:  # noqa: BLE001 - tracking must not break chat
            logger.debug("Token usage recording failed for %s: %s",
                         provider_id, error)
            return None

    def usage(self, provider_id):
        """Return the tracked usage entry for a provider."""
        try:
            return dict(self._manager.usage(provider_id))
        except Exception as error:  # noqa: BLE001
            logger.debug("Usage query failed for %s: %s", provider_id, error)
            return {}

    def snapshot(self):
        """Return a full per-provider usage snapshot (no secrets)."""
        try:
            return self._manager.snapshot()
        except Exception as error:  # noqa: BLE001
            logger.debug("Quota snapshot failed: %s", error)
            return {"day": None, "providers": {}}

    def provider_summary(self, provider_id):
        """Summarize one provider's usage for the dashboard."""
        entry = self.usage(provider_id)
        if not entry:
            return {
                "provider": provider_id,
                "requests": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cached_input_tokens": 0,
                "errors": 0,
                "rate_limit_responses": 0,
                "last_success": None,
            }
        return {
            "provider": provider_id,
            "requests": entry.get("requests", 0),
            "input_tokens": entry.get("input_tokens", 0),
            "output_tokens": entry.get("output_tokens", 0),
            "cached_input_tokens": entry.get("cached_input_tokens", 0),
            "total_tokens": (entry.get("input_tokens", 0)
                             + entry.get("output_tokens", 0)),
            "errors": entry.get("errors", 0),
            "rate_limit_responses": entry.get("rate_limit_responses", 0),
            "last_success": entry.get("last_success"),
            "last_error": entry.get("last_error"),
        }

    def all_providers_summary(self):
        snap = self.snapshot()
        return {
            "day": snap.get("day"),
            "providers": {
                pid: self.provider_summary(pid)
                for pid in (snap.get("providers") or {})
            },
        }

    def record_from_provider_response(self, provider_id, data):
        """Extract actual usage from a provider response and record it.

        Handles OpenAI-style ``usage``, Anthropic ``usage``, Gemini
        ``usageMetadata`` and Ollama ``prompt_eval_count``/``eval_count``.
        Returns the extracted (input, output, cached) tuple or None.
        """
        if not isinstance(data, dict):
            return None
        usage = data.get("usage")
        input_tokens = output_tokens = cached_input_tokens = None
        if isinstance(usage, dict):
            input_tokens = usage.get("prompt_tokens") or usage.get(
                "input_tokens") or usage.get("promptTokenCount")
            output_tokens = usage.get("completion_tokens") or usage.get(
                "output_tokens") or usage.get("candidatesTokenCount")
            cached_input_tokens = usage.get("cached_input_tokens")
        # Ollama-style top-level fields.
        if input_tokens is None and "prompt_eval_count" in data:
            input_tokens = data.get("prompt_eval_count")
        if output_tokens is None and "eval_count" in data:
            output_tokens = data.get("eval_count")
        if input_tokens is None and output_tokens is None:
            return None
        self.record(provider_id,
                    input_tokens=_as_int(input_tokens),
                    output_tokens=_as_int(output_tokens),
                    cached_input_tokens=_as_int(cached_input_tokens),
                    status="success")
        return input_tokens, output_tokens, cached_input_tokens


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
