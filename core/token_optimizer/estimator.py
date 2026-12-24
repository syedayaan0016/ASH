"""Provider-specific token estimation.

Dependency-free (no tiktoken): character-based estimation with per-provider
and per-model factors tuned to common tokenizer behavior. Actual usage,
where a provider exposes it (usageMetadata / usage / prompt_eval_count), is
authoritative and overrides estimates. All estimates are conservative (round
up) so budgets are never exceeded unexpectedly.

These are estimates, not exact token counts. The optimizer reports estimates
separately from actuals so the dashboard can show both and the user can see
the gap.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("ash.token_optimizer.estimator")

DEFAULT_CHARS_PER_TOKEN = 4.0

PROVIDER_FACTORS = {
    "openai": 4.0,
    "gemini": 4.0,
    "anthropic": 3.7,
    "groq": 3.6,
    "openrouter": 3.8,
    "sambanova": 3.6,
    "cloudflare-workers-ai": 3.6,
    "ollama": 4.0,
    "llama-cpp": 4.0,
    "perplexity": 3.8,
    "deepseek": 3.6,
}

MODEL_FACTORS = {
    "gpt-4": 3.9,
    "gpt-4o": 3.9,
    "gpt-4o-mini": 3.9,
    "gpt-3.5-turbo": 4.0,
    "claude-3": 3.6,
    "claude-3-5": 3.6,
    "claude-3-5-haiku": 3.6,
    "claude-3-5-sonnet": 3.6,
    "gemini-2.0": 4.0,
    "gemini-2.5": 4.0,
    "llama-3.3": 3.5,
    "llama-3.1": 3.5,
    "llama3.2": 3.6,
    "@cf/meta/llama-3.1-8b-instruct": 3.6,
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast": 3.5,
}


def chars_per_token(provider_id, model=None):
    factor = PROVIDER_FACTORS.get(provider_id, DEFAULT_CHARS_PER_TOKEN)
    if model:
        model_l = model.lower()
        for key, value in MODEL_FACTORS.items():
            if key in model_l:
                return value
    return factor


def estimate_tokens(text, provider_id=None, model=None):
    if not isinstance(text, str):
        return 0
    if not text:
        return 0
    factor = chars_per_token(provider_id, model)
    return max(0, int(-(-len(text) / factor)))


def estimate_messages(messages, provider_id=None, model=None):
    total = 0
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        content = message.get("content", "")
        if isinstance(content, str):
            total += estimate_tokens(content, provider_id, model)
        total += 4  # per-message overhead
    return total


def estimate_chat_prompt(system_prompt, messages, question, provider_id=None,
                         model=None):
    total = estimate_tokens(system_prompt or "", provider_id, model)
    total += estimate_messages(messages, provider_id, model)
    total += estimate_tokens(question or "", provider_id, model)
    return total
