"""Provider adapter layer for the AI Collaboration Bridge.

This module does NOT duplicate `providers.llm` or `providers.quota`. Instead it
delegates to the existing router and quota manager, exposing a collaboration-
facing contract that the engine and SAGE can reason about without a second
quota source of truth.

Exported symbols:
- ProviderRequest / ProviderResponse dataclasses
- available_providers() → list of provider names that are currently eligible
- provider_status() → per-capability status snapshot
- chat(messages, **kwargs) → provider reply (rerouted through the shared router)
- chat_stream(messages, **kwargs) → SSE-style chunks
- classify_error(exc) → structured failure
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from providers.llm import get_router, chat as _chat, chat_stream as _chat_stream, \
    available_providers as _available, provider_status as _status, classify_error as _classify_error, \
    ProviderFailure, ProviderError
from providers.quota import get_quota_manager, QuotaManager

# ---------------------------------------------------------------------------
# Collaboration-facing request/response contracts
# ---------------------------------------------------------------------------

@dataclass
class ProviderRequest:
    """Request to dispatch a chat completion through the shared router.

    This is the only contract the collaboration engine uses; it does NOT
    contain API keys, secrets, or provider-specific fields. All routing
    (availability, cooldown, quota, paid safety, local-only) is handled by
    the shared `providers.llm` layer.
    """
    messages: List[Dict[str, Any]]
    """List of message dicts with 'role' and 'content' keys. Content will be
    redacted via `redact_mapping` before being sent to any provider."""
    required_capabilities: Optional[List[str]] = None
    """Optional capabilities that the caller wants the provider to support
    (e.g. ["system_prompt", "json_output"]). If specified, providers that
    do not declare those capabilities are skipped by the router."""
    temperature: float = 0.7
    """Sampling temperature; defaults to the router default."""
    max_tokens: Optional[int] = None
    """Maximum tokens in reply; None means provider default."""
    timeout: Optional[float] = None
    """Per-request timeout in seconds; None means router default."""
    cancel_event: Any = None
    """Optional cancellation event/flag; the router respects it."""
    provider: Optional[str] = None
    """Explicit provider name; if None the router selects automatically."""
    fallback: bool = True
    """Whether the router should fall back to another provider if the
    selected one fails or exhausts its quota."""


@dataclass
class ProviderResponse:
    """Reply from a provider after router dispatch.

    All secrets are redacted before the response is stored or transmitted.
    """
    content: str
    """The assistant's reply text (secrets redacted)."""
    provider: str
    model: str
    usage: Dict[str, int]
    """Token usage: {'input_tokens': int, 'output_tokens': int}."""
    finish_reason: str
    """Why the provider stopped (e.g. 'stop', 'length', 'tool_calls')."""
    redacts: List[str] = field(default_factory=list)
    """List of redaction notes applied to this response."""


# ---------------------------------------------------------------------------
# Public API: thin delegation to shared router/quota
# ---------------------------------------------------------------------------

def available_providers(required_capabilities: Optional[List[str]] = None) -> List[str]:
    """Return provider names currently eligible for routing.

    Delegates to `providers.llm.available()` which checks cooldowns,
    quota, `ASH_FREE_ONLY`/`ASH_LOCAL_ONLY`/`ASH_PREFER_LOCAL` policy,
    and the provider priority order.

    Parameters
    ----------
    required_capabilities : list of str, optional
        If given, only providers declaring ALL of these capabilities are
        returned. The check is a subset match against each provider's
        declared capability flags.
    """
    return _available(required_capabilities=required_capabilities)


def provider_status() -> Dict[str, Any]:
    """Return a per-provider status snapshot.

    Delegates to `providers.llm.provider_status()`. This does not expose
    quota internals or secrets; only availability, cooldown and basic
    metadata.
    """
    return _status()


def chat(messages: List[Dict[str, Any]],
         *,
         required_capabilities: Optional[List[str]] = None,
         temperature: float = 0.7,
         max_tokens: Optional[int] = None,
         timeout: Optional[float] = None,
         provider: Optional[str] = None,
         fallback: bool = True,
         cancel_event: Any = None,) -> ProviderResponse:
    """Generate a reply through the shared LLM router.

    This is the collaboration engine's only path to provider calls. It
    delegates entirely to `providers.llm.chat()` after redacting any
    secrets in the messages payload.

    Returns a `ProviderResponse` whose fields are populated from the
    router's result; all secrets have been redacted.
    """
    # Redact messages before they touch the router (defense in depth)
    from mcp_hub.security import redact_mapping
    redacted_msgs = [redact_mapping(m) if isinstance(m, dict) else m for m in messages]

    router_result = _chat(
        messages=redacted_msgs,
        required_capabilities=required_capabilities,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=timeout,
        provider=provider,
        fallback=fallback,
        cancel_event=cancel_event,
    )

    # Build ProviderResponse from router result
    usage_dict = {}
    if hasattr(router_result, "usage") and router_result.usage:
        usage_dict = {
            "input_tokens": getattr(router_result.usage, "input_tokens", 0),
            "output_tokens": getattr(router_result.usage, "output_tokens", 0),
        }

    redacts: List[str] = []
    # If the router result carries a redaction note, surface it
    if hasattr(router_result, "redacts") and router_result.redacts:
        redacts = list(router_result.redacts)

    return ProviderResponse(
        content=redact_secrets(router_result.content) if hasattr(router_result, "content") else "",
        provider=getattr(router_result, "provider", "unknown"),
        model=getattr(router_result, "model", "unknown"),
        usage=usage_dict,
        finish_reason=getattr(router_result, "finish_reason", "stop"),
        redacts=redacts,
    )


def chat_stream(messages: List[Dict[str, Any]],
                *,
                required_capabilities: Optional[List[str]] = None,
                temperature: float = 0.7,
                max_tokens: Optional[int] = None,
                timeout: Optional[float] = None,
                provider: Optional[str] = None,
                fallback: bool = True,
                cancel_event: Any = None,) -> ProviderResponse:
    """Stream a reply through the shared LLM router.

    Delegates to `providers.llm.chat_stream()`. Same contract as `chat()` but
    for SSE-style chunked responses. Currently not fully implemented at the
    router level for all providers; falls back to single-chunk `chat()` result.
    """
    from mcp_hub.security import redact_mapping
    redacted_msgs = [redact_mapping(m) if isinstance(m, dict) else m for m in messages]

    try:
        router_result = _chat_stream(
            messages=redacted_msgs,
            required_capabilities=required_capabilities,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            provider=provider,
            fallback=fallback,
            cancel_event=cancel_event,
        )
    except (NotImplementedError, TypeError):
        # Fall back to single-chunk chat
        return chat(
            messages=messages,
            required_capabilities=required_capabilities,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            provider=provider,
            fallback=fallback,
            cancel_event=cancel_event,
        )

    from mcp_hub.security import redact_secrets
    return ProviderResponse(
        content=redact_secrets(getattr(router_result, "content", "")),
        provider=getattr(router_result, "provider", "unknown"),
        model=getattr(router_result, "model", "unknown"),
        usage={},
        finish_reason=getattr(router_result, "finish_reason", "stop"),
        redacts=[],
    )


def classify_error(exc: Exception) -> Dict[str, Any]:
    """Wrap a provider exception into a collaboration-safe dict.

    No raw error messages or tracebacks leak out; only structured codes.
    """
    return _classify_error(exc)


def usage_snapshot() -> Dict[str, Any]:
    """Return quota usage snapshot from the shared manager.

    This is read-only introspection; it does NOT modify quota state.
    """
    return _usage()


# ---------------------------------------------------------------------------
# Module init guard
# ---------------------------------------------------------------------------

# This module imports from `providers.llm` and `providers.quota` which are
# already loaded at ASH import time. No circular imports exist because we
# only read from those modules and never import `collaboration.*` back into
# the provider layer.
