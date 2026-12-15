"""Unified provider registry for ASH.

Declarative metadata for every supported provider: identifier, endpoint,
models, authentication method, capabilities, free-tier eligibility, known
rate limits / token limit, health status, availability, retry policy and
privacy classification.

Unknown values are stored as ``None``; the registry never assumes an
unknown quota, rate limit or token limit is unlimited.

This module is metadata only: it never performs network I/O, never reads
secret values, and never treats an endpoint as reachable without a probe.
Availability is recomputed from the environment on every lookup, so a key
added or removed at runtime is reflected immediately.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import re
from dataclasses import dataclass, replace
from urllib.parse import urlsplit

logger = logging.getLogger("ash.providers.registry")

MAX_COOLDOWN_SECONDS = 3600
_TRUE_FLAGS = {"1", "true", "yes", "on"}
_FALSE_FLAGS = {"0", "false", "no", "off"}
_WARNED_FLAGS = set()

PROVIDER_IDS = (
    "gemini", "groq", "cloudflare-workers-ai", "openrouter", "sambanova",
    "ollama", "llama-cpp", "openai", "anthropic", "perplexity", "deepseek",
)

# Cloudflare account ids are opaque, but they are interpolated into a URL
# path. Reject anything that could escape the /accounts/<id>/ segment.
CLOUDFLARE_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def env_flag(name):
    """Return a boolean environment flag, or ``None`` when unset/unknown.

    Recognized spellings are case-insensitive: ``1/true/yes/on`` and
    ``0/false/no/off``. Unknown non-empty values are treated as unset and
    logged once so a typo cannot silently weaken a privacy or spend guard.
    """
    raw = os.getenv(name)
    if raw is None:
        return None
    value = raw.strip().lower()
    if not value:
        return None
    if value in _TRUE_FLAGS:
        return True
    if value in _FALSE_FLAGS:
        return False
    if name not in _WARNED_FLAGS:
        _WARNED_FLAGS.add(name)
        logger.warning(
            "Ignoring unrecognized boolean value for %s; treating it as unset.",
            name,
        )
    return None


def clamp_cooldown(seconds, *, default=None):
    """Clamp a cooldown to ``[1, MAX_COOLDOWN_SECONDS]``.

    ``None``/garbage falls back to ``default``; a non-positive value also
    falls back to ``default`` so a ``Retry-After: 0`` cannot disable a
    cooldown entirely.
    """
    try:
        value = int(seconds)
    except (TypeError, ValueError):
        value = default
    if value is None:
        return None
    if value <= 0:
        value = default
        if value is None:
            return None
    return max(1, min(MAX_COOLDOWN_SECONDS, value))


@dataclass(frozen=True)
class ProviderInfo:
    """Static, declarative metadata for one provider."""

    id: str
    endpoint: str | None
    models: tuple
    auth: dict
    capabilities: dict
    free_tier: bool | None
    rate_limit: dict | None
    token_limit: int | None
    health_status: str
    availability: bool | None
    retry_policy: dict
    privacy: str


def _key_auth(env_name):
    return {"type": "api_key", "env": env_name}


def _none_auth():
    return {"type": "none"}


def _model(*models):
    return tuple(models)


def _provider(pid, *, endpoint=None, models=(), auth=None, capabilities=None,
               free_tier=None, rate_limit=None, token_limit=None,
               health_status="unknown", availability=None, retry_policy=None,
               privacy="public"):
    return ProviderInfo(
        id=pid,
        endpoint=endpoint,
        models=_model(*models),
        auth=auth if auth is not None else _none_auth(),
        capabilities=capabilities or {"chat": True, "json": False,
                                       "streaming": False, "system_prompt": False,
                                       "local": False},
        free_tier=free_tier,
        rate_limit=rate_limit,
        token_limit=token_limit,
        health_status=health_status,
        availability=availability,
        retry_policy=retry_policy or {
            "max_attempts": 3, "backoff": "exponential",
            "honor_retry_after": True,
        },
        privacy=privacy,
    )


def _build_registry():
    return {
        "gemini": _provider(
            "gemini",
            endpoint="https://generativelanguage.googleapis.com/v1beta",
            models=("gemini-2.0-flash", "gemini-2.5-flash"),
            auth=_key_auth("GEMINI_API_KEY"),
            capabilities={"chat": True, "json": False, "streaming": False,
                          "system_prompt": True, "local": False},
            free_tier=True,
            rate_limit=None,
            health_status="unknown",
            privacy="public",
        ),
        "groq": _provider(
            "groq",
            endpoint="https://api.groq.com/openai/v1",
            models=("llama-3.3-70b-versatile",),
            auth=_key_auth("GROQ_API_KEY"),
            capabilities={"chat": True, "json": False, "streaming": False,
                          "system_prompt": True, "local": False},
            free_tier=True,
            rate_limit={"requests_per_minute": 30, "daily_requests": 1000},
            health_status="unknown",
            privacy="public",
        ),
        "cloudflare-workers-ai": _provider(
            "cloudflare-workers-ai",
            endpoint="https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
            models=(
                "@cf/meta/llama-3.1-8b-instruct",
                "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
            ),
            auth=_key_auth("CLOUDFLARE_WORKERS_AI_API_KEY"),
            capabilities={"chat": True, "json": False, "streaming": False,
                          "system_prompt": True, "local": False},
            free_tier=True,
            rate_limit=None,
            health_status="unknown",
            privacy="public",
        ),
        "openrouter": _provider(
            "openrouter",
            endpoint="https://openrouter.ai/api/v1",
            models=("meta-llama/llama-3.3-70b-instruct:free",),
            auth=_key_auth("OPENROUTER_API_KEY"),
            capabilities={"chat": True, "json": False, "streaming": False,
                          "system_prompt": True, "local": False},
            free_tier=True,
            rate_limit={"requests_per_minute": 20, "daily_requests": 50},
            health_status="unknown",
            privacy="public",
        ),
        "sambanova": _provider(
            "sambanova",
            endpoint="https://api.sambanova.ai/v1",
            models=("Meta-Llama-3.3-70B-Instruct",),
            auth=_key_auth("SAMBA_NOVA_API_KEY"),
            capabilities={"chat": True, "json": False, "streaming": False,
                          "system_prompt": True, "local": False},
            free_tier=True,
            rate_limit={"requests_per_minute": 20},
            health_status="unknown",
            privacy="public",
        ),
        "ollama": _provider(
            "ollama",
            endpoint="http://localhost:11434",
            models=("llama3.2",),
            auth=_none_auth(),
            capabilities={"chat": True, "json": False, "streaming": False,
                          "system_prompt": True, "local": True},
            free_tier=True,
            rate_limit=None,
            health_status="unknown",
            privacy="local",
        ),
        "llama-cpp": _provider(
            "llama-cpp",
            endpoint="http://localhost:8080/v1",
            models=("local-model",),
            auth=_none_auth(),
            capabilities={"chat": True, "json": False, "streaming": False,
                          "system_prompt": True, "local": True},
            free_tier=True,
            rate_limit=None,
            health_status="unknown",
            privacy="local",
        ),
        "openai": _provider(
            "openai",
            endpoint="https://api.openai.com/v1",
            models=("gpt-4o-mini",),
            auth=_key_auth("OPENAI_API_KEY"),
            capabilities={"chat": True, "json": False, "streaming": False,
                          "system_prompt": True, "local": False},
            free_tier=False,
            rate_limit=None,
            health_status="unknown",
            privacy="public",
        ),
        "anthropic": _provider(
            "anthropic",
            endpoint="https://api.anthropic.com/v1",
            models=("claude-3-5-haiku-20241022",),
            auth=_key_auth("ANTHROPIC_API_KEY"),
            capabilities={"chat": True, "json": False, "streaming": False,
                          "system_prompt": True, "local": False},
            free_tier=False,
            rate_limit=None,
            health_status="unknown",
            privacy="public",
        ),
        "perplexity": _provider(
            "perplexity",
            endpoint="https://api.perplexity.ai",
            models=("sonar",),
            auth=_key_auth("PERPLEXITY_API_KEY"),
            capabilities={"chat": True, "json": False, "streaming": False,
                          "system_prompt": True, "local": False},
            free_tier=False,
            rate_limit=None,
            health_status="unknown",
            privacy="public",
        ),
        "deepseek": _provider(
            "deepseek",
            endpoint="https://api.deepseek.com",
            models=("deepseek-chat",),
            auth=_key_auth("DEEPSEEK_API_KEY"),
            capabilities={"chat": True, "json": False, "streaming": False,
                          "system_prompt": True, "local": False},
            free_tier=None,
            rate_limit=None,
            health_status="unknown",
            privacy="public",
        ),
    }


REGISTRY = _build_registry()


def _env(name):
    return os.getenv(name, "").strip()


def is_available(pid):
    """Return current availability from configuration.

    Cloud providers are available when every required value is present.
    Local providers return ``None`` (unknown) because availability needs a
    real probe; the adapter performs that probe with a short timeout and a
    cache. ``None`` is never treated as "available" by callers.
    """
    info = REGISTRY.get(pid)
    if info is None:
        return False
    if info.privacy == "local":
        return None
    if pid == "cloudflare-workers-ai":
        return bool(_env("CLOUDFLARE_WORKERS_AI_API_KEY")
                    or _env("CLOUDFLARE_API_TOKEN")) and \
            validate_cloudflare_account_id(_env("CLOUDFLARE_ACCOUNT_ID"))
    if info.auth.get("type") == "api_key":
        return bool(_env(info.auth.get("env", "")))
    return True


def get_provider(pid):
    """Return metadata for a provider id with current availability, or None."""
    info = REGISTRY.get(pid)
    if info is None:
        return None
    return replace(info, availability=is_available(pid))


def registry():
    """Return the registry as a plain dict (metadata only, secrets excluded)."""
    return {
        pid: {
            "id": info.id,
            "endpoint": info.endpoint,
            "models": list(info.models),
            "auth": {"type": info.auth["type"]},
            "capabilities": dict(info.capabilities),
            "free_tier": info.free_tier,
            "rate_limit": info.rate_limit,
            "token_limit": info.token_limit,
            "health_status": info.health_status,
            "availability": is_available(pid),
            "retry_policy": info.retry_policy,
            "privacy": info.privacy,
        }
        for pid, info in REGISTRY.items()
    }


def registry_status():
    """Machine-readable registry status (no secrets)."""
    return registry()


def provider_ids():
    return tuple(REGISTRY)


def provider_limits():
    """Known daily limits for quota accounting.

    Only declared values are returned; an unknown limit is omitted so the
    quota manager reports it as unknown instead of unlimited.
    """
    result = {}
    for pid, info in REGISTRY.items():
        rate = info.rate_limit or {}
        daily_requests = rate.get("daily_requests")
        tokens_per_day = rate.get("tokens_per_day")
        if tokens_per_day is None:
            tokens_per_day = info.token_limit
        if daily_requests is None and tokens_per_day is None:
            continue
        result[pid] = {
            "requests_per_day": daily_requests,
            "tokens_per_day": tokens_per_day,
        }
    return result


def validate_cloudflare_account_id(value):
    """Validate the opaque account id before interpolating it into a URL."""
    return bool(value) and bool(CLOUDFLARE_ACCOUNT_RE.fullmatch(value))


def validate_local_endpoint(url):
    """Validate a local provider endpoint (SSRF protection).

    Local providers (ollama, llama.cpp) must target a literal loopback
    address. Credentials in the URL, query strings and fragments are
    rejected so the endpoint cannot be abused to redirect a request or leak
    a secret.
    """
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return False
    if parts.scheme not in ("http", "https"):
        return False
    if parts.username or parts.password:
        return False
    if parts.query or parts.fragment:
        return False
    if port is not None and not 1 <= port <= 65535:
        return False
    host = parts.hostname
    if not host:
        return False
    if host in _LOCAL_HOSTS:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback
