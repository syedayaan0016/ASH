"""Usage and cost reporting for the token optimizer.

Produces dashboard-ready reports: per-provider usage, estimated vs actual
tokens, cache effectiveness, and estimated savings. Includes a benchmark
helper to record "before optimization" (baseline) vs "after optimization"
runs so savings are measured, not claimed.

All cost figures are estimates based on list prices; they are labeled as
estimates and never presented as billing.
"""

from __future__ import annotations

import logging
import time

from core.token_optimizer.cache import TokenCacheEffectiveness
from core.token_optimizer.tracker import TokenUsageTracker

logger = logging.getLogger("ash.token_optimizer.reporter")

# Estimated USD cost per 1K tokens (input / output). Informational only;
# actual billing depends on the provider and the user's plan.
ESTIMATED_USD_PER_1K = {
    "gemini": {"input": 0.00, "output": 0.00},   # free tier
    "groq": {"input": 0.00, "output": 0.00},     # free tier
    "cloudflare-workers-ai": {"input": 0.00, "output": 0.00},
    "openrouter": {"input": 0.00, "output": 0.00},  # free models
    "sambanova": {"input": 0.00, "output": 0.00},  # free tier
    "ollama": {"input": 0.00, "output": 0.00},     # local
    "llama-cpp": {"input": 0.0, "output": 0.0},    # local
    "openai": {"input": 0.15, "output": 0.60},     # gpt-4o-mini approx
    "anthropic": {"input": 0.80, "output": 4.00},  # claude-3-5-haiku approx
    "perplexity": {"input": 0.50, "output": 0.50},  # sonar approx
    "deepseek": {"input": 0.14, "output": 0.28},   # deepseek-chat approx
}


class TokenReporter:
    """Builds usage/cost reports from the usage tracker."""

    def __init__(self, tracker=None):
        self._tracker = tracker or TokenUsageTracker()

    def usage_report(self):
        snap = self._tracker.snapshot()
        providers = (snap or {}).get("providers", {})
        report = {
            "day": snap.get("day"),
            "generated_at": time.time(),
            "providers": {},
            "totals": {
                "requests": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cached_input_tokens": 0,
                "errors": 0,
                "estimated_usd": 0.0,
            },
        }
        for pid, entry in providers.items():
            inp = entry.get("input_tokens", 0)
            out = entry.get("output_tokens", 0)
            cached = entry.get("cached_input_tokens", 0)
            requests = entry.get("requests", 0)
            cost = self._estimate_cost(pid, inp, out)
            report["providers"][pid] = {
                "requests": requests,
                "input_tokens": inp,
                "output_tokens": out,
                "cached_input_tokens": cached,
                "total_tokens": inp + out,
                "errors": entry.get("errors", 0),
                "rate_limit_responses": entry.get("rate_limit_responses", 0),
                "estimated_usd": cost,
                "last_success": entry.get("last_success"),
            }
            report["totals"]["requests"] += requests
            report["totals"]["input_tokens"] += inp
            report["totals"]["output_tokens"] += out
            report["totals"]["cached_input_tokens"] += cached
            report["totals"]["errors"] += entry.get("errors", 0)
            report["totals"]["estimated_usd"] += cost
        report["totals"]["total_tokens"] = (
            report["totals"]["input_tokens"] + report["totals"]["output_tokens"])
        report["totals"]["estimated_usd"] = round(
            report["totals"]["estimated_usd"], 6)
        report["cache_effectiveness"] = TokenCacheEffectiveness.compute(snap)
        return report

    @staticmethod
    def _estimate_cost(provider_id, input_tokens, output_tokens):
        rates = ESTIMATED_USD_PER_1K.get(provider_id,
                                         {"input": 0.0, "output": 0.0})
        return round((input_tokens / 1000) * rates["input"]
                     + (output_tokens / 1000) * rates["output"], 6)

    def savings_report(self, baseline=None, current=None):
        """Compare a baseline (before optimization) with current (after).

        ``baseline`` and ``current`` are usage-report dicts. Returns estimated
        tokens saved and cost saved, labeled as estimates.
        """
        baseline = baseline or {"totals": {}}
        current = current or self.usage_report()

        b_tok = baseline.get("totals", {}).get("total_tokens", 0)
        c_tok = current.get("totals", {}).get("total_tokens", 0)
        b_cost = baseline.get("totals", {}).get("estimated_usd", 0.0)
        c_cost = current.get("totals", {}).get("estimated_usd", 0.0)

        tokens_saved = max(0, b_tok - c_tok)
        cost_saved = round(max(0.0, b_cost - c_cost), 6)
        savings_pct = round((tokens_saved / b_tok * 100) if b_tok else 0.0, 2)

        return {
            "baseline_total_tokens": b_tok,
            "current_total_tokens": c_tok,
            "tokens_saved_estimate": tokens_saved,
            "savings_percent_estimate": savings_pct,
            "baseline_estimated_usd": round(b_cost, 6),
            "current_estimated_usd": c_cost,
            "cost_saved_estimate_usd": cost_saved,
            "label": "estimate (actual savings depend on real provider usage)",
        }


class BenchmarkRecorder:
    """Records named benchmark runs (before/after) for honest comparison.

    Stores runs in memory for the current process; the dashboard can surface
    the latest before/after pair.
    """

    def __init__(self):
        self._runs = {}

    def record(self, name, tokens, requests=None, cost_usd=None,
               metadata=None):
        run = {
            "name": name,
            "tokens": tokens,
            "requests": requests or 0,
            "cost_usd": cost_usd or 0.0,
            "at": time.time(),
            "metadata": metadata or {},
        }
        self._runs[name] = run
        return run

    def compare(self, before_name, after_name):
        before = self._runs.get(before_name)
        after = self._runs.get(after_name)
        if not before or not after:
            return None
        tokens_saved = max(0, before["tokens"] - after["tokens"])
        cost_saved = round(max(0.0, before["cost_usd"] - after["cost_usd"]), 6)
        return {
            "before": before,
            "after": after,
            "tokens_saved_estimate": tokens_saved,
            "cost_saved_estimate_usd": cost_saved,
            "savings_percent_estimate": round(
                (tokens_saved / before["tokens"] * 100)
                if before["tokens"] else 0.0, 2),
        }

    def list(self):
        return dict(self._runs)


# Module-level defaults shared across the app.
DEFAULT_REPORTER = TokenReporter()
DEFAULT_BENCHMARK = BenchmarkRecorder()
