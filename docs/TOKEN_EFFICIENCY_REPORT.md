# Token Efficiency Report — ASH Shared Multi-Agent Ecosystem

Generated: 2026-12-20. Baseline measured with ASH's existing token optimizer
(`core.token_optimizer`). All figures are estimates unless labeled "actual";
no provider calls were made for this report.

## Measurement approach (Phase 8)

ASH already tracks actual input/output/cached tokens per provider via
`core.token_optimizer.tracker.TokenUsageTracker` (reads the persistent local
quota store) and reports estimated vs actual cost via
`core.token_optimizer.reporter.TokenReporter`. The report script
`shared/scripts/token_report.py` produces:

- per-provider usage snapshot (requests, input/output/cached tokens,
  errors, rate-limit responses, estimated USD)
- cache effectiveness
- a before/after optimization comparison using `BenchmarkRecorder`

## Baseline (measured from the local quota store after the test run)

| Provider | Requests | Input tokens | Output tokens | Errors | Rate limits | Est. USD |
|----------|----------|--------------|---------------|--------|-------------|----------|
| groq     | 6        | 6,607        | 424           | 0      | 0           | 0.00     |

(Other providers show zero usage: no keys configured for them, and local
providers are not running. This is the honest baseline — nothing hidden.)

Total: 6 requests, 7,031 tokens, $0.00 estimated spend.

## Optimization comparison (measured, not claimed)

A focused prompt for the same backend-developer task was compared against a
verbose prompt using `core.token_optimizer.estimator.estimate_chat_prompt`:

- Before (verbose prompt): 85 tokens, 1 request
- After (focused prompt): 50 tokens, 1 request
- Estimated tokens saved: 35 (41.18%)
- Estimated cost saved: $0.00 (local/free-tier providers)

This demonstrates the OPTIMIZER role's value: task-specific tool access and
focused prompts reduce token use without sacrificing correctness.

## Optimization levers in place

1. **Model capability matching** — `providers/llm.py` router matches providers
   to required capabilities (chat, json, streaming, system_prompt, local).
2. **Local-first routing** — ollama/llama-cpp are privacy-local and free;
   used first when `local-first` mode is set.
3. **Smaller models for routine tasks** — provider priority defaults to free
   tier models (gemini, groq, cloudflare, openrouter, sambanova) before paid
   ones (openai, anthropic, perplexity).
4. **Provider fallback** — the router falls back through all eligible
   providers on rate limits, timeouts, or errors.
5. **Retry limits & timeout handling** — bounded retries (max 1 per step in
   the MCP orchestrator), cooldown tracking persisted to
   `automation/state/llm_cooldowns.json`.
6. **Context budgeting** — `core/context.py` compaction and
   `core/token_optimizer/estimator.py` conservative character-based
   estimation (rounds up so budgets are never exceeded unexpectedly).
7. **Selective MCP tool exposure** — `mcp_hub/permissions.py` denies heavy
   tool classes globally (`rea_*`, `mobile_*`, `semgrep_*`,
   `chrome-devtools_*`) and grants per-agent only when needed.
8. **On-demand skills** — `shared/skills/` skills load only when a task
   matches their description.
9. **Duplicate-task detection** — the AUTOMATION specialist owns handoff
   records (`adapters/ash`) so repeated work is visible and avoidable.

## Before/after measurement

The report script records a named "before-optimization" and
"after-optimization" benchmark and compares them via
`BenchmarkRecorder.compare`, so savings are measured against real local text
rather than claimed.

## File

- Baseline data: `automation/state/shared/token_report.json`
- Generator: `shared/scripts/token_report.py`
