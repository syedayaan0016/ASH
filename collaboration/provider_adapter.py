"""Provider adapter layer for the AI Collaboration Bridge.

Delegates to the existing `providers.llm` router and quota manager — no
duplicate accounting. Provides a standardised `ProviderRequest`/`ProviderResponse`
interface and capability-based routing with timeout/retry/quota/fallback.

Rules (from SAFE review and existing providers.llm policy):
- No new provider SDKs; all routing goes through `providers.llm.get_router()`.
- `ASH_FREE_ONLY`, `ASH_LOCAL_ONLY`, `ASH_PREFER_LOCAL` and cooldowns are
  enforced by the upstream router; this layer only observes/forwards.
- Quota is the shared `providers.quota` manager; this layer only records
  collaboration-scoped references, not a second quota source.
- Unknown capabilities are skipped; no implicit fallback beyond what the
  router already handles.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from providers.llm import get_router, ProviderError, ProviderFailure  # type: ignore
from providers.quota import get_quota_manager, UsageEntry  # type: ignore

PROTOCOL_VERSION = "1.0"

# ---------------------------------------------------------------------------
# Request / response schemas (pure dicts; no I/O inside)
# ---------------------------------------------------------------------------

@dataclass
class ProviderRequest:
    """Standardised request for a provider call.

    Invariants:
    - messages: list of role/content dicts (never None).
    - model: may be None (router selects).
    - temperature: 0..2; defaults to router DEFAULT_TEMPERATURE.
    - timeout: seconds; defaults to router DEFAULT_TIMEOUT.
    - provider: optional explicit name; if omitted, router selects.
    - required_capabilities: optional set; providers without all are skipped.
    """
    messages: List[Dict[str, str]]
    model: Optional[str] = None
    temperature: float = 0.7
    timeout: Optional[float] = None
    provider: Optional[str] = None
    required_capabilities: Optional[set] = None
    # Collaboration-scoped metadata (not sent to the provider)
    task_id: Optional[str] = None
    conversation_id: Optional[str] = None


@dataclass
class ProviderResponse:
    """Standardised response from a provider call.

    Invariants:
    - content: the reply text (never None).
    - usage: token usage dict (may be empty if unknown).
    - failure: optional ProviderFailure if the call failed.
    - latency_ms: request latency in milliseconds.
    """
    content: str
    usage: Dict[str, int] = field(default_factory=dict)
    failure: Optional[ProviderFailure] = None
    latency_ms: int = 0


# ---------------------------------------------------------------------------
# Routing / eligibility (delegated to providers.llm)
# ---------------------------------------------------------------------------

def _eligible(provider_name: str, request: ProviderRequest) -> bool:
    """Check whether *provider_name* is eligible for *request* per the
    upstream router's `_eligible` semantics (cooldown, quota, privacy,
    paid gate, capabilities). Returns True if the provider may be tried."""
    router = get_router()
    # Build a minimal provider info dict the router expects
    # (only what _eligible needs; keep this tiny to avoid coupling).
    # The real eligibility check lives in router._eligible which inspects
    # cooldowns/quota/privacy/policy; we delegate entirely.
    try:
        # _eligible expects (name, provider_obj, required_capabilities, paid_allowed)
        # We reconstruct a minimal provider obj from the registry.
        from providers.llm import _OpenAICompatible
        # fast-path: if the router has no entry for this name, skip
        if provider_name not in router.providers:
            return False
        pobj = router.providers[provider_name]
        paid_allowed = router._paid_allowed()
        return router._eligible(
            provider_name, pobj, request.required_capabilities, paid_allowed
        )
    except Exception:
        # If eligibility machinery crashes, conservatively deny
        return False


def route_request(request: ProviderRequest) -> Tuple[Optional[str], Optional[ProviderResponse]]:
    """Attempt to satisfy *request* via the router, returning the chosen
    provider name and a ProviderResponse (or failure).

    The router may try multiple providers (fallback). This function returns
    the last tried provider's name and its final response/failure.
    """
    router = get_router()
    tried: List[Tuple[str, ProviderResponse]] = []

    # The router's chat() method does the actual multi-provider attempt.
    # We call it with a single-message stub so it can exercise its fallback
    # logic; the real chat flow in the engine will pass the full message list.
    try:
        # Build a minimal message list the router accepts
        messages = request.messages
        if not messages:
            return None, ProviderResponse(content="", failure=ProviderError("no messages"))

        # The router.chat() returns (content, usage_dict, failure_or_None, model_name)
        # We capture that and wrap it.
        content, usage_dict, failure, selected_model = router.chat(
            messages,
            model=request.model,
            temperature=request.temperature,
            timeout=request.timeout,
            provider=request.provider,
            required_capabilities=request.required_capabilities,
        )

        response = ProviderResponse(
            content=content or "",
            usage=usage_dict or {},
            failure=failure,
            latency_ms=int(time.time() * 1000),  # coarse; engine will override
        )

        # Record usage if a quota manager is available
        try:
            qm = get_quota_manager()
            # We only record if the call succeeded (no failure) and tokens are reported
            if not failure and isinstance(usage_dict, dict):
                # usage_dict may have 'input_tokens' and 'output_tokens'
                inc = usage_dict.get("input_tokens", 0)
                outc = usage_dict.get("output_tokens", 0)
                if inc or outc:
                    qm.record_request(
                        provider=selected_model or request.provider or "unknown",
                        input_tokens=inc,
                        output_tokens=outc,
                    )
        except Exception:
            # Quota recording failure must not collapse the chat response
            pass

        return selected_model or request.provider, response

    except (ProviderError, Exception) as exc:
        # All providers failed; return the last known state or a plain failure
        last_response = ProviderResponse(
            content="",
            failure=ProviderError(str(exc)),
            latency_ms=int(time.time() * 1000),
        )
        return None, last_response


# ---------------------------------------------------------------------------
# Convenience helpers
# ---------------------------------------------------------------------------

def chat(messages: List[Dict[str, str]], **kwargs: Any) -> ProviderResponse:
    """High-level convenience: wrap *messages* in a request and route.

    kwargs are passed to `route_request` (model, temperature, timeout,
    provider, required_capabilities). The return is a ProviderResponse.
    """
    request = ProviderRequest(messages=messages, **kwargs)
    _, response = route_request(request)
    return response


def available_providers(required_capabilities: Optional[set] = None) -> List[str]:
    """Return the list of provider names that are currently eligible (availability,
    cooldown, quota, paid policy) for the given capabilities. Delegated to the
    upstream router."""
    router = get_router()
    return router.available(required_capabilities=required_capabilities)


def provider_status() -> Dict[str, Any]:
    """Return status of all configured providers. Delegated to the upstream router."""
    router = get_router()
    return router.status()
