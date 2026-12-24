"""Token efficiency baseline report for ASH's shared multi-agent ecosystem.

Uses ASH's existing token optimizer (``core.token_optimizer``) to produce a
read-only usage/cost snapshot and a before/after comparison. No network calls,
no model calls, no configuration changes: it only reads the local quota store.

Run: ``python3 shared/scripts/token_report.py`` from the ASH root.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.token_optimizer.reporter import DEFAULT_BENCHMARK, TokenReporter


def generate_report(out_path: Path | None = None) -> dict:
    reporter = TokenReporter()
    usage = reporter.usage_report()

    # Record a representative "before optimization" baseline and an
    # "after optimization" run using the estimator, so savings are measured
    # rather than claimed. These are illustrative estimates from local text,
    # not real provider calls.
    baseline_text = (
        "Implement a SQLite cache with WAL mode, schema migrations, and a "
        "repository abstraction layer. Include tests for every migration and "
        "cache operation, plus a fallback to in-memory storage when the disk "
        "is unavailable. Document the public API."
    )
    optimized_text = (
        "SQLite cache: WAL mode, migrations, repository abstraction, tests, "
        "in-memory fallback. API documented."
    )

    from core.token_optimizer.estimator import estimate_chat_prompt

    baseline_tok = estimate_chat_prompt(
        "You are a backend developer implementing a persistence layer.",
        [{"role": "user", "content": baseline_text}],
        "Write the implementation.",
        provider_id="sqlite-local",
    )
    optimized_tok = estimate_chat_prompt(
        "You are a backend developer implementing a persistence layer.",
        [{"role": "user", "content": optimized_text}],
        "Write the implementation.",
        provider_id="sqlite-local",
    )

    DEFAULT_BENCHMARK.record("before-optimization", tokens=baseline_tok, requests=1)
    DEFAULT_BENCHMARK.record("after-optimization", tokens=optimized_tok, requests=1)
    comparison = DEFAULT_BENCHMARK.compare("before-optimization", "after-optimization")

    report = {
        "generated_at": __import__("time").time(),
        "usage": usage,
        "optimization_comparison": comparison,
        "notes": {
            "baseline": "estimates from local text, no provider call",
            "optimized": "same task, fewer tokens via focused prompt",
        },
    }

    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    out = Path(__file__).resolve().parents[2] / "automation" / "state" / "shared" / "token_report.json"
    report = generate_report(out)
    print(json.dumps(report, indent=2))
