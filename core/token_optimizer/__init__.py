"""ASH Multi-Model Token Optimizer.

Provider-specific token estimation, actual usage tracking, model selection,
fallback, context caching and usage/cost reporting. Integrates with ASH's
existing provider router (``providers.llm``) and quota store
(``providers.quota``).

All estimation is dependency-free; provider-reported usage is authoritative
where available.
"""

from core.token_optimizer.estimator import (
    estimate_messages, estimate_tokens, estimate_chat_prompt,
    chars_per_token,
)
from core.token_optimizer.tracker import TokenUsageTracker
from core.token_optimizer.selector import ModelSelector
from core.token_optimizer.fallback import OptimizedRouter
from core.token_optimizer.cache import ContextReuseCache, DEFAULT_CACHE
from core.token_optimizer.reporter import TokenReporter, DEFAULT_REPORTER, DEFAULT_BENCHMARK

__all__ = [
    "estimate_messages", "estimate_tokens", "estimate_chat_prompt",
    "chars_per_token", "TokenUsageTracker", "ModelSelector",
    "OptimizedRouter", "ContextReuseCache", "DEFAULT_CACHE", "TokenReporter",
    "DEFAULT_REPORTER", "DEFAULT_BENCHMARK",
]
