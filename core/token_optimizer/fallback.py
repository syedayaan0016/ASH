"""Token-optimized routing with fallback.

Wraps ASH's existing LLMRouter so the first eligible provider is chosen by the
token-aware ModelSelector, and failures fall back through the remaining
eligible providers. Tracks estimated vs actual tokens per call for the
reporter/dashboard.

Does not replace the existing router: it is an opt-in layer used by the
token-optimized chat path and the dashboard.
"""

from __future__ import annotations

import logging
import time

from providers.llm import (ProviderError, get_router, chat as llm_chat)

from core.token_optimizer.estimator import estimate_chat_prompt, estimate_tokens
from core.token_optimizer.selector import ModelSelector, SelectionError
from core.token_optimizer.tracker import TokenUsageTracker

logger = logging.getLogger("ash.token_optimizer.fallback")


class CallResult:
    """Outcome of one optimized chat call."""

    def __init__(self, provider, model, text, estimated_input_tokens,
                 estimated_output_tokens, actual_input_tokens=None,
                 actual_output_tokens=None, cached=False, elapsed_ms=0.0,
                 error=None, error_type=None):
        self.provider = provider
        self.model = model
        self.text = text
        self.estimated_input_tokens = estimated_input_tokens
        self.estimated_output_tokens = estimated_output_tokens
        self.actual_input_tokens = actual_input_tokens
        self.actual_output_tokens = actual_output_tokens
        self.cached = cached
        self.elapsed_ms = elapsed_ms
        self.error = error
        self.error_type = error_type
        self.ok = error is None and bool(text)

    def to_dict(self):
        return {
            "provider": self.provider,
            "model": self.model,
            "estimated_input_tokens": self.estimated_input_tokens,
            "estimated_output_tokens": self.estimated_output_tokens,
            "estimated_total_tokens": (self.estimated_input_tokens
                                       + self.estimated_output_tokens),
            "actual_input_tokens": self.actual_input_tokens,
            "actual_output_tokens": self.actual_output_tokens,
            "cached": self.cached,
            "elapsed_ms": self.elapsed_ms,
            "ok": self.ok,
            "error": self.error,
            "error_type": self.error_type,
        }


class OptimizedRouter:
    """Token-aware router: select best provider, fall back on failure."""

    def __init__(self, router=None, tracker=None, selector=None):
        self._router = router or get_router()
        self._tracker = tracker or TokenUsageTracker()
        self._selector = selector or ModelSelector(self._router)

    def chat(self, messages, *, task_type="chat", preferred_provider=None,
             require_local=False, model=None, temperature=0.7,
             max_tokens=1024, system_prompt="", question="",
             cache=None, estimate_only=False):
        """Run a chat call through the token-optimized path.

        Returns a CallResult. On total failure returns a CallResult with
        ok=False and an error (does not raise, so callers can degrade).
        """
        provider_id = preferred_provider
        selected_model = model
        reason = ""

        if not provider_id:
            try:
                provider_id, selected_model, reason = self._selector.select(
                    task_type=task_type, preferred_provider=preferred_provider,
                    require_local=require_local)
            except SelectionError as error:
                return CallResult(None, None, "", 0, 0,
                                  error=str(error), error_type="selection")

        # Estimate input tokens before calling.
        estimated_input = estimate_chat_prompt(
            system_prompt or "", messages, question or "",
            provider_id=provider_id, model=selected_model)
        estimated_output = estimate_tokens(str(max_tokens) or "x",
                                           provider_id, selected_model)

        # The system prompt is part of the prompt, not just an estimate:
        # prepend it once and send the same messages on every attempt.
        request_messages = (
            [{"role": "system", "content": system_prompt}, *messages]
            if system_prompt else messages
        )

        start = time.monotonic()
        text = None
        last_error = None
        actual_input = actual_output = cached = None

        try:
            if cache:
                cached_hit = cache.get(provider_id, system_prompt,
                                       messages, question)
                if cached_hit is not None:
                    text = cached_hit
                    cached = True
                    actual_input = estimated_input
                    actual_output = estimate_tokens(text, provider_id,
                                                    selected_model)

            if text is None:
                text = llm_chat(
                    request_messages, model=selected_model,
                    temperature=temperature,
                    max_tokens=max_tokens, provider=provider_id)
                if cache:
                    cache.put(provider_id, system_prompt, messages, question,
                              text)
        except ProviderError as exc:
            # Python deletes the ``as`` name when the except block ends, so it
            # must be copied into a variable that outlives the handler.
            last_error = str(exc)
            logger.warning("Optimized chat failed on %s: %s",
                           provider_id, last_error)
            # Fall back to the router's own fallback order, excluding the
            # failed provider.
            candidates = [
                n for n in self._router.available()
                if n != provider_id
                and (not require_local
                     or self._router._privacy(n) == "local")
            ]
            for fallback_provider in candidates:
                try:
                    info = self._router._info(fallback_provider)
                    fb_model = info.models[0] if (info and info.models) else None
                    text = llm_chat(
                        request_messages, model=fb_model or model,
                        temperature=temperature, max_tokens=max_tokens,
                        provider=fallback_provider)
                    provider_id = fallback_provider
                    selected_model = fb_model
                    reason += f"; fell back to {fallback_provider}"
                    break
                except ProviderError as fb_error:
                    logger.debug("Fallback %s failed: %s",
                                 fallback_provider, fb_error)
                    continue

        elapsed_ms = (time.monotonic() - start) * 1000

        if text is None:
            return CallResult(provider_id, selected_model, "",
                              estimated_input, estimated_output,
                              error=last_error or "all providers failed",
                              elapsed_ms=elapsed_ms)

        # Record actual usage from the thread-local usage captured by the
        # router call (providers.llm sets _USAGE during _call).
        from providers.llm import _take_usage
        usage = _take_usage(provider_id) or {}
        actual_input = usage.get("input_tokens", actual_input)
        actual_output = usage.get("output_tokens", actual_output)

        self._tracker.record(
            provider_id,
            input_tokens=actual_input,
            output_tokens=actual_output,
            cached_input_tokens=actual_input if cached else None,
            status="success" if not last_error else "error",
        )

        return CallResult(
            provider_id, selected_model, text or "",
            estimated_input, estimated_output,
            actual_input_tokens=actual_input,
            actual_output_tokens=actual_output,
            cached=bool(cached),
            elapsed_ms=elapsed_ms,
            error=last_error,
        )
