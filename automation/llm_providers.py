"""Backward-compatibility shim for the shared provider layer.

The implementation lives in ``providers.llm``. This module re-exports the
public API so existing imports (``automation.llm_providers``) keep working.
New code should import from ``providers.llm`` directly.
"""

from providers.llm import (  # noqa: F401
    LLMRouter,
    ProviderError,
    available_providers,
    chat,
    classify_error,
    classify_provider_error,
    diagnose_error,
    error_type,
    extract_json,
    get_router,
    normalize_code,
    provider_status,
    sanitize_error,
)