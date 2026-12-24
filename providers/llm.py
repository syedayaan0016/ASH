"""Multi-provider LLM client for ASH.

Supports the providers ASH can use for planning, code generation and review:

    OpenAI (ChatGPT), Anthropic (Claude), Google (Gemini), Perplexity,
    DeepSeek, Groq, OpenRouter, SambaNova, Cloudflare Workers AI,
    and local Ollama / llama.cpp instances. (11 adapters)

Every provider is optional: availability is determined by the presence of its
API key in the environment (or, for Ollama, by a reachable local server).
The router tries providers in priority order and automatically falls back on
rate limits, timeouts or errors, so development can continue even when a
single provider is unavailable or out of free credits.

Design goals:
  * No provider SDKs - only ``requests`` + ``python-dotenv`` (already required).
  * Uniform ``chat(messages, ...) -> str`` interface.
  * Safe defaults: low temperature, bounded tokens, timeouts.
  * Cooldown tracking persisted to ``automation/state/llm_cooldowns.json``.
"""

import datetime
import json
import logging
import os
import platform
import re
import threading
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote

import requests
from dotenv import load_dotenv

from providers import registry as _provider_registry
from providers.quota import QuotaStoreError
from providers.registry import clamp_cooldown, env_flag

# Neutral, self-contained project root (do not depend on automation.safety).
PROJECT_ROOT = Path(__file__).resolve().parents[1]

load_dotenv(PROJECT_ROOT / ".env")

STATE_DIR = PROJECT_ROOT / "automation" / "state"
COOLDOWN_FILE = STATE_DIR / "llm_cooldowns.json"

logger = logging.getLogger("ash.providers.llm")

# Quota-store failures are logged once per provider until the store recovers;
# a permanently unwritable store must not flood the log on every request.
_QUOTA_STORE_WARNED = set()

DEFAULT_TIMEOUT = 60
DEFAULT_TEMPERATURE = 0.2
DEFAULT_MAX_TOKENS = 2048
OLLAMA_AVAILABILITY_TTL = 30

# Mission priority: Gemini, Groq, Cloudflare Workers AI, OpenRouter,
# SambaNova (experimental), then local (ollama, llama.cpp). Legacy
# cloud providers follow for backward compatibility.
DEFAULT_PRIORITY = [
    "gemini",
    "groq",
    "cloudflare-workers-ai",
    "openrouter",
    "sambanova",
    "ollama",
    "llama-cpp",
    "openai",
    "anthropic",
    "perplexity",
    "deepseek",
]


class ProviderError(Exception):
    """Raised when a provider cannot produce a response.

    ``status_code`` and ``retry_after`` are optional structured hints used
    by the router for cooldown decisions. They never contain secrets.
    """

    def __init__(self, message, *, status_code=None, retry_after=None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


class StreamInterrupted(Exception):
    """A provider stream failed after deltas were already yielded.

    ``partial`` is the joined text yielded so far, ``provider`` is the id
    of the provider whose stream was interrupted, and ``error`` is the
    exception that ended the stream.
    """

    def __init__(self, partial, provider, error):
        self.partial = partial
        self.provider = provider
        self.error = error
        message = f"stream interrupted for provider '{provider}'"
        if error is not None:
            message = f"{message}: {error}"
        super().__init__(message)


# Per-thread token usage reported by the last adapter call. A shared provider
# instance can serve concurrent requests, so usage must not live on the
# provider object itself.
_USAGE = threading.local()


def _set_usage(provider_id, input_tokens=None, output_tokens=None):
    if not hasattr(_USAGE, "values"):
        _USAGE.values = {}
    _USAGE.values[provider_id] = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }


def _take_usage(provider_id):
    values = getattr(_USAGE, "values", {})
    return values.pop(provider_id, None)


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _usage_from_openai(data):
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        return None, None
    return (_as_int(usage.get("prompt_tokens")),
            _as_int(usage.get("completion_tokens")))


def parse_retry_after(value, now=None):
    """Parse ``Retry-After`` (seconds or HTTP date) into seconds.

    Returns ``None`` for missing or invalid values so callers can apply a
    conservative default instead of inventing a delay.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return max(0, int(text))
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    current = now or datetime.datetime.now(datetime.timezone.utc)
    return max(0, int((when - current).total_seconds()))


def normalize_code(content):
    """Convert AI output into clean Python source (shared helper)."""
    if not isinstance(content, str):
        raise TypeError("AI response must be text.")

    content = content.strip()

    if "\\n" in content and "\n" not in content:
        content = content.replace("\\r\\n", "\n")
        content = content.replace("\\n", "\n")

    lines = content.splitlines()

    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]

    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]

    return "\n".join(lines).strip()


import re as _re

_SECRET_REDACTION_PATTERNS = (
    _re.compile(r"gsk_[A-Za-z0-9_-]+"),
    _re.compile(r"sk-[A-Za-z0-9_-]+"),
    _re.compile(r"AIza[A-Za-z0-9_-]+"),
    _re.compile(r"Bearer\s+\S+", _re.IGNORECASE),
    _re.compile(r"api[_-]?key\s*[:=]\s*\S+", _re.IGNORECASE),
    _re.compile(r"(?:access|auth|api)?[_-]?token\s*[:=]\s*\S+", _re.IGNORECASE),
    _re.compile(r"(?:x-api-key|authorization)\s*[:=]\s*\S+", _re.IGNORECASE),
    _re.compile(r"(?:[?&](?:key|token|api_key|access_token)=)[^&\s]+", _re.IGNORECASE),
)


def sanitize_error(exc):
    """Return a redacted, truncated diagnostic string for an exception.

    Never includes API keys, authorization headers or other secrets.
    """
    text = str(exc)
    for pattern in _SECRET_REDACTION_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text[:500]


def _iter_balanced_json(text, opener, closer):
    """Yield balanced chunks, ignoring delimiters inside JSON strings.

    The previous fallback counted every ``{``/``}`` or ``[``/``]``, so a
    value such as ``"}"`` ended the chunk early and valid JSON was rejected.
    Escape sequences inside strings are respected as well.
    """
    in_string = False
    escaped = False
    start = None
    depth = 0
    for index, char in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
            continue
        if char == opener:
            if start is None:
                start = index
                depth = 0
            depth += 1
        elif char == closer and start is not None:
            depth -= 1
            if depth == 0:
                yield text[start:index + 1]
                start = None


def extract_json(text):
    """Extract a JSON object or array from an LLM response."""
    if not isinstance(text, str) or not text.strip():
        return None

    candidate = text.strip()

    # Strip markdown fences.
    if candidate.startswith("```"):
        lines = candidate.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        candidate = "\n".join(lines).strip()

    # Try the whole thing first.
    for attempt in (candidate,):
        try:
            return json.loads(attempt)
        except json.JSONDecodeError:
            pass

    # Fall back to the first balanced JSON structure. Braces and brackets
    # inside quoted strings are ignored by _iter_balanced_json.
    candidates = []
    for opener, closer in (("{", "}"), ("[", "]")):
        for chunk in _iter_balanced_json(candidate, opener, closer):
            candidates.append((candidate.find(chunk), chunk))
    for _, chunk in sorted(candidates):
        try:
            return json.loads(chunk)
        except json.JSONDecodeError:
            continue

    return None


def _load_cooldowns():
    try:
        if COOLDOWN_FILE.exists():
            data = json.loads(COOLDOWN_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {k: float(v) for k, v in data.items() if isinstance(v, (int, float))}
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    return {}


def _save_cooldowns(cooldowns):
    tmp = None
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = COOLDOWN_FILE.with_name(
            f".{COOLDOWN_FILE.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        tmp.write_text(json.dumps(cooldowns, indent=2), encoding="utf-8")
        os.replace(tmp, COOLDOWN_FILE)
    except OSError:
        pass
    finally:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass


class _OpenAICompatible:
    """Base adapter for OpenAI-style chat/completions endpoints."""

    requires_key = True

    def __init__(self, name, env_key, base_url, default_model, extra_headers=None,
                 requires_key=True, is_local=False):
        self.name = name
        self.env_key = env_key
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model
        self.extra_headers = extra_headers or {}
        self.requires_key = requires_key
        self.is_local = is_local

    def api_key(self):
        return os.getenv(self.env_key, "").strip()

    def is_available(self):
        return bool(self.api_key()) if self.requires_key else True

    def chat(self, messages, model=None, temperature=DEFAULT_TEMPERATURE,
             max_tokens=DEFAULT_MAX_TOKENS, timeout=DEFAULT_TIMEOUT):
        key = self.api_key()
        if self.requires_key and not key:
            raise ProviderError(f"{self.name}: missing {self.env_key}.")

        model = model or self.default_model
        url = f"{self.base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.requires_key:
            headers["Authorization"] = f"Bearer {key}"
        headers.update(self.extra_headers)

        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        response = _request_with_retry(
            "POST", url, headers=headers, json=payload, timeout=timeout,
            provider_id=self.name, local=self.is_local,
        )
        data = response.json()
        _set_usage(self.name, *_usage_from_openai(data))
        choices = data.get("choices", [])
        if not choices:
            raise ProviderError(f"{self.name}: no choices returned.")
        choice = choices[0] if isinstance(choices[0], dict) else {}
        message = choice.get("message") or {}
        content = message.get("content")
        text = content.strip() if isinstance(content, str) else ""
        if not text:
            raise ProviderError(
                self._empty_response_reason(message, choice, max_tokens)
            )
        return text

    def _empty_response_reason(self, message, choice, max_tokens):
        """Explain an empty ``message.content`` without inventing a reply.

        A reasoning model can spend the whole ``max_tokens`` budget on hidden
        reasoning and return ``content: ""`` with ``finish_reason: "length"``.
        That is a real upstream empty response, not a parsing bug, but the
        generic wording hid the cause.
        """
        finish = str(choice.get("finish_reason") or "")
        refusal = message.get("refusal")
        if isinstance(refusal, str) and refusal.strip():
            return (f"{self.name}: request refused: "
                    f"{sanitize_error(refusal)[:200]}")
        reasoning = message.get("reasoning") or message.get("reasoning_content")
        has_reasoning = isinstance(reasoning, str) and bool(reasoning.strip())
        if finish == "content_filter":
            return (f"{self.name}: response blocked by the provider's "
                    "content filter.")
        if finish == "length":
            detail = (f"{self.name}: response was truncated before any visible "
                      f"content (max_tokens={max_tokens}).")
            if has_reasoning:
                detail += " The model spent the budget on hidden reasoning."
            return detail
        if has_reasoning:
            return (f"{self.name}: the model returned only hidden reasoning, "
                    "no visible content.")
        suffix = f" (finish_reason={finish})" if finish else ""
        return f"{self.name}: empty response{suffix}."

    def _resolved_base_url(self):
        """Base URL for a streaming request (subclasses may adjust it)."""
        return self.base_url

    def stream(self, messages, model=None, temperature=DEFAULT_TEMPERATURE,
               max_tokens=DEFAULT_MAX_TOKENS, timeout=DEFAULT_TIMEOUT):
        """Yield reply deltas from the OpenAI-compatible SSE endpoint.

        Raises ``ProviderError`` before yielding anything on configuration,
        HTTP or network failure (so the router can fall back to the next
        candidate); a failure after deltas exist propagates as-is for the
        router to wrap in ``StreamInterrupted``. One attempt only: the
        router owns fallback, and retrying a consumed stream would
        duplicate text the user may already have seen.
        """
        key = self.api_key()
        if self.requires_key and not key:
            raise ProviderError(f"{self.name}: missing {self.env_key}.")

        model = model or self.default_model
        url = f"{self._resolved_base_url()}/chat/completions"
        headers = {"Content-Type": "application/json",
                   "Accept": "text/event-stream"}
        if self.requires_key:
            headers["Authorization"] = f"Bearer {key}"
        headers.update(self.extra_headers)

        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        request_kwargs = {
            "headers": headers, "json": payload, "timeout": timeout,
            "stream": True, "allow_redirects": False,
        }
        if self.is_local:
            request_kwargs["proxies"] = {"http": None, "https": None}
        try:
            response = requests.request("POST", url, **request_kwargs)
        except requests.RequestException as error:
            raise ProviderError(
                f"network error: {sanitize_error(error)}") from error

        status = getattr(response, "status_code", 0)
        if status == 429:
            delay = clamp_cooldown(
                parse_retry_after((getattr(response, "headers", {}) or {})
                                  .get("Retry-After")),
                default=300,
            )
            _record_rate_limit(self.name, retry_delay=delay)
            raise ProviderError(
                "rate limited (HTTP 429).", status_code=429,
                retry_after=delay,
            )
        if status >= 400:
            raise ProviderError(
                f"HTTP {status}: {_safe_detail(response)}", status_code=status,
            )

        yielded = False
        reasoning_seen = False
        finish_reason = ""
        try:
            for raw_line in response.iter_lines(decode_unicode=True):
                if raw_line is None:
                    continue
                line = raw_line.decode("utf-8", "replace") \
                    if isinstance(raw_line, (bytes, bytearray)) \
                    else str(raw_line)
                line = line.strip()
                if not line or line.startswith(":") or \
                        not line.startswith("data:"):
                    continue
                payload_text = line[len("data:"):].strip()
                if payload_text == "[DONE]":
                    break
                try:
                    data = json.loads(payload_text)
                except ValueError as error:
                    raise ProviderError(
                        f"{self.name}: invalid stream data.") from error
                if isinstance(data, dict) and isinstance(
                        data.get("usage"), dict):
                    _set_usage(self.name, *_usage_from_openai(data))
                for choice in data.get("choices", []) \
                        if isinstance(data, dict) else []:
                    delta = choice.get("delta") or {}
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        yielded = True
                        yield content
                    elif isinstance(delta.get("reasoning"), str) \
                            and delta["reasoning"]:
                        reasoning_seen = True
                    if choice.get("finish_reason"):
                        finish_reason = str(choice["finish_reason"])
        except requests.RequestException as error:
            raise ProviderError(
                f"network error: {sanitize_error(error)}") from error
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # noqa: BLE001 - closing is best-effort
                    pass
        if not yielded:
            if finish_reason == "content_filter":
                raise ProviderError(
                    f"{self.name}: stream blocked by the provider's content "
                    "filter."
                )
            if finish_reason == "length":
                detail = (f"{self.name}: stream ended before any visible content "
                          "(max_tokens reached)")
                if reasoning_seen:
                    detail += "; the model spent the budget on hidden reasoning"
                raise ProviderError(detail + ".")
            if reasoning_seen:
                raise ProviderError(
                    f"{self.name}: the model returned only hidden reasoning, "
                    "no visible content."
                )
            raise ProviderError(f"{self.name}: empty response.")


class OpenAIProvider(_OpenAICompatible):
    def __init__(self):
        super().__init__(
            "openai", "OPENAI_API_KEY",
            "https://api.openai.com/v1",
            os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        )


class DeepSeekProvider(_OpenAICompatible):
    def __init__(self):
        super().__init__(
            "deepseek", "DEEPSEEK_API_KEY",
            "https://api.deepseek.com",
            os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
        )


class GroqProvider(_OpenAICompatible):
    def __init__(self):
        super().__init__(
            "groq", "GROQ_API_KEY",
            "https://api.groq.com/openai/v1",
            os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
        )


class PerplexityProvider(_OpenAICompatible):
    def __init__(self):
        super().__init__(
            "perplexity", "PERPLEXITY_API_KEY",
            "https://api.perplexity.ai",
            os.getenv("PERPLEXITY_MODEL", "sonar"),
        )


class OpenRouterProvider(_OpenAICompatible):
    def __init__(self):
        super().__init__(
            "openrouter", "OPENROUTER_API_KEY",
            "https://openrouter.ai/api/v1",
            os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free"),
            extra_headers={
                "HTTP-Referer": "https://github.com/ash-assistant",
                "X-Title": "ASH",
            },
        )


class SambaNovaProvider(_OpenAICompatible):
    """SambaNova Cloud (OpenAI-compatible, free tier without a card)."""

    def __init__(self):
        super().__init__(
            "sambanova", "SAMBA_NOVA_API_KEY",
            "https://api.sambanova.ai/v1",
            os.getenv("SAMBA_NOVA_MODEL", "Meta-Llama-3.3-70B-Instruct"),
        )


class CloudflareWorkersAIProvider(_OpenAICompatible):
    """Cloudflare Workers AI chat, OpenAI-compatible endpoint.

    Requires both an API token and the account id. The account id is
    validated before it is interpolated into the URL so a malformed or
    hostile value cannot redirect the request.
    """

    def __init__(self):
        super().__init__(
            "cloudflare-workers-ai", "CLOUDFLARE_WORKERS_AI_API_KEY",
            "https://api.cloudflare.com/client/v4/accounts",
            os.getenv("CLOUDFLARE_WORKERS_AI_MODEL",
                      "@cf/meta/llama-3.1-8b-instruct"),
        )

    def api_key(self):
        return (os.getenv("CLOUDFLARE_WORKERS_AI_API_KEY", "").strip()
                or os.getenv("CLOUDFLARE_API_TOKEN", "").strip())

    def _account_id(self):
        account = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
        if not _provider_registry.validate_cloudflare_account_id(account):
            return None
        return account

    def is_available(self):
        return bool(self.api_key() and self._account_id())

    def _resolved_base_url(self):
        account = self._account_id()
        if account is None:
            raise ProviderError(
                "cloudflare-workers-ai: missing or invalid CLOUDFLARE_ACCOUNT_ID."
            )
        self.base_url = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{account}/ai/v1"
        )
        return self.base_url

    def chat(self, messages, model=None, temperature=DEFAULT_TEMPERATURE,
             max_tokens=DEFAULT_MAX_TOKENS, timeout=DEFAULT_TIMEOUT):
        account = self._account_id()
        if account is None:
            raise ProviderError(
                "cloudflare-workers-ai: missing or invalid CLOUDFLARE_ACCOUNT_ID."
            )
        self.base_url = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{account}/ai/v1"
        )
        return super().chat(
            messages, model=model, temperature=temperature,
            max_tokens=max_tokens, timeout=timeout,
        )


class LlamaCppProvider(_OpenAICompatible):
    """llama.cpp's OpenAI-compatible local server.

    The endpoint must be loopback (SSRF protection) and no credential is
    required. Availability is probed with a short timeout and cached.
    """

    requires_key = False

    def __init__(self):
        super().__init__(
            "llama-cpp", "LLAMACPP_ENDPOINT",
            "http://localhost:8080/v1",
            os.getenv("LLAMACPP_MODEL", "local-model"),
            requires_key=False,
            is_local=True,
        )
        self._availability_cache = None

    def endpoint(self):
        return os.getenv("LLAMACPP_ENDPOINT", "http://localhost:8080").strip()

    def base_url_for(self):
        endpoint = self.endpoint().rstrip("/")
        if endpoint.endswith("/v1"):
            return endpoint
        return endpoint + "/v1"

    def api_key(self):
        return self.endpoint()

    def is_available(self):
        now = time.monotonic()
        if self._availability_cache is not None:
            checked_at, available = self._availability_cache
            if now - checked_at < OLLAMA_AVAILABILITY_TTL:
                return available

        endpoint = self.endpoint()
        try:
            if not _provider_registry.validate_local_endpoint(endpoint):
                available = False
            else:
                base = self.base_url_for()
                response = requests.get(
                    f"{base}/models", timeout=3, allow_redirects=False,
                    proxies={"http": None, "https": None},
                )
                available = response.status_code == 200
        except requests.RequestException:
            available = False

        self._availability_cache = (now, available)
        return available

    def _resolved_base_url(self):
        if not _provider_registry.validate_local_endpoint(self.endpoint()):
            raise ProviderError("llama-cpp: endpoint must be a loopback address.")
        self.base_url = self.base_url_for()
        return self.base_url

    def chat(self, messages, model=None, temperature=DEFAULT_TEMPERATURE,
             max_tokens=DEFAULT_MAX_TOKENS, timeout=DEFAULT_TIMEOUT):
        if not _provider_registry.validate_local_endpoint(self.endpoint()):
            raise ProviderError("llama-cpp: endpoint must be a loopback address.")
        self.base_url = self.base_url_for()
        return super().chat(
            messages, model=model, temperature=temperature,
            max_tokens=max_tokens, timeout=timeout,
        )


class AnthropicProvider:
    def __init__(self):
        self.name = "anthropic"
        self.env_key = "ANTHROPIC_API_KEY"

    def api_key(self):
        return os.getenv(self.env_key, "").strip()

    def is_available(self):
        return bool(self.api_key())

    def chat(self, messages, model=None, temperature=DEFAULT_TEMPERATURE,
             max_tokens=DEFAULT_MAX_TOKENS, timeout=DEFAULT_TIMEOUT):
        key = self.api_key()
        if not key:
            raise ProviderError("anthropic: missing ANTHROPIC_API_KEY.")

        model = model or os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-20241022")

        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        convo = [
            {"role": m["role"], "content": m["content"]}
            for m in messages
            if m.get("role") in ("user", "assistant")
        ]

        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": convo,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)

        response = _request_with_retry(
            "POST", url, headers=headers, json=payload, timeout=timeout,
            provider_id=self.name
        )
        data = response.json()
        usage = data.get("usage") if isinstance(data, dict) else None
        if isinstance(usage, dict):
            _set_usage(self.name, _as_int(usage.get("input_tokens")),
                       _as_int(usage.get("output_tokens")))
        content = data.get("content", [])
        text = "".join(
            part.get("text", "") for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        ).strip()
        if not text:
            raise ProviderError("anthropic: empty response.")
        return text


class GeminiProvider:
    def __init__(self):
        self.name = "gemini"
        self.env_key = "GEMINI_API_KEY"

    def api_key(self):
        return os.getenv(self.env_key, "").strip()

    def is_available(self):
        return bool(self.api_key())

    def chat(self, messages, model=None, temperature=DEFAULT_TEMPERATURE,
             max_tokens=DEFAULT_MAX_TOKENS, timeout=DEFAULT_TIMEOUT):
        key = self.api_key()
        if not key:
            raise ProviderError("gemini: missing GEMINI_API_KEY.")

        model = model or os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{quote(model, safe='')}:generateContent?key={quote(key, safe='')}"
        )

        contents = []
        system_instruction = None
        for m in messages:
            role = m.get("role")
            text = m.get("content", "")
            if role == "system":
                system_instruction = text
                continue
            gemini_role = "model" if role == "assistant" else "user"
            contents.append({"role": gemini_role, "parts": [{"text": text}]})

        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        response = _request_with_retry(
            "POST", url, headers={"Content-Type": "application/json"},
            json=payload, timeout=timeout, provider_id=self.name
        )
        data = response.json()
        usage = data.get("usageMetadata") if isinstance(data, dict) else None
        if isinstance(usage, dict):
            _set_usage(self.name, _as_int(usage.get("promptTokenCount")),
                       _as_int(usage.get("candidatesTokenCount")))
        candidates = data.get("candidates", [])
        if not candidates:
            raise ProviderError("gemini: no candidates returned.")
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        if not text:
            raise ProviderError("gemini: empty response.")
        return text


class OllamaProvider:
    def __init__(self):
        self.name = "ollama"
        self.env_key = "OLLAMA_HOST"
        self._availability_cache = None

    def api_key(self):
        return os.getenv("OLLAMA_HOST", "http://localhost:11434").strip()

    def is_available(self):
        now = time.monotonic()
        if self._availability_cache is not None:
            checked_at, available = self._availability_cache
            if now - checked_at < OLLAMA_AVAILABILITY_TTL:
                return available

        host = self.api_key()
        try:
            if not _provider_registry.validate_local_endpoint(host):
                return False
            response = requests.get(
                f"{host}/api/tags", timeout=3, allow_redirects=False,
                proxies={"http": None, "https": None},
            )
            available = response.status_code == 200
        except requests.RequestException:
            available = False

        self._availability_cache = (now, available)
        return available

    def chat(self, messages, model=None, temperature=DEFAULT_TEMPERATURE,
             max_tokens=DEFAULT_MAX_TOKENS, timeout=DEFAULT_TIMEOUT):
        host = self.api_key()
        if not _provider_registry.validate_local_endpoint(host):
            raise ProviderError("ollama: endpoint must be a loopback address.")
        model = model or os.getenv("OLLAMA_MODEL", "llama3.2")
        url = f"{host}/api/chat"
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        response = _request_with_retry(
            "POST", url, headers={"Content-Type": "application/json"},
            json=payload, timeout=timeout, provider_id=self.name, local=True,
        )
        data = response.json()
        _set_usage(self.name, _as_int(data.get("prompt_eval_count")),
                   _as_int(data.get("eval_count")))
        message = data.get("message", {})
        text = (message.get("content") or "").strip()
        if not text:
            raise ProviderError("ollama: empty response.")
        return text


def _record_rate_limit(provider_id, retry_delay=None):
    """Record a 429 on the quota manager and set a cooldown.

    The router treats the provider as failed and moves on to the next
    eligible provider; the same provider is not retried within the
    cooldown (avoids retry storms).
    """
    if not provider_id:
        return
    try:
        from providers.quota import get_quota_manager
        manager = get_quota_manager()
        manager.record_rate_limit(provider_id)
        delay = retry_delay if retry_delay is not None else 300
        manager.set_cooldown(provider_id, delay)
    except Exception:
        pass


def _safe_detail(response):
    """Extract a bounded, redacted error detail from an HTTP response."""
    try:
        detail = response.json()
    except (ValueError, AttributeError):
        detail = getattr(response, "text", "") or ""
    return sanitize_error(Exception(str(detail)))


def _request_with_retry(method, url, *, headers=None, json=None, timeout=DEFAULT_TIMEOUT,
                        max_attempts=3, provider_id=None, local=False):
    last_error = None
    for attempt in range(max_attempts):
        request_kwargs = {
            "headers": headers, "json": json, "timeout": timeout,
            "allow_redirects": False,
        }
        if local:
            # A loopback request must never be routed through an environment
            # proxy: that would send local prompts to a third party.
            request_kwargs["proxies"] = {"http": None, "https": None}
        try:
            response = requests.request(method, url, **request_kwargs)
        except requests.RequestException as error:
            last_error = ProviderError(
                f"network error: {sanitize_error(error)}"
            )
            if attempt < max_attempts - 1:
                time.sleep(2 ** attempt)
            continue

        status = getattr(response, "status_code", 0)
        response_headers = getattr(response, "headers", {}) or {}

        if status == 429:
            delay = clamp_cooldown(
                parse_retry_after(response_headers.get("Retry-After")),
                default=300,
            )
            _record_rate_limit(provider_id, retry_delay=delay)
            # Never retry a rate-limited request in this call: another
            # provider is tried instead, and this provider is cooled down.
            raise ProviderError(
                "rate limited (HTTP 429).", status_code=429,
                retry_after=delay,
            )

        if 500 <= status < 600:
            delay = clamp_cooldown(
                parse_retry_after(response_headers.get("Retry-After"))
            )
            last_error = ProviderError(
                f"server error (HTTP {status}).", status_code=status,
                retry_after=delay,
            )
            if attempt < max_attempts - 1:
                time.sleep(min(delay if delay is not None else 2 ** attempt, 30))
            continue

        if not getattr(response, "ok", 200 <= status < 300):
            raise ProviderError(
                f"HTTP {status}: {_safe_detail(response)}",
                status_code=status,
            )

        return response

    raise last_error or ProviderError("request failed after retries.")


def _warn_quota_store_once(provider_id, message):
    """Log a quota-store failure once per provider until it recovers."""
    if provider_id in _QUOTA_STORE_WARNED:
        return
    _QUOTA_STORE_WARNED.add(provider_id)
    logger.warning(message, provider_id)


def _record_success(provider_id, usage=None):
    """Record a successful request in the persistent quota manager."""
    if not provider_id:
        return
    try:
        from providers.quota import get_quota_manager
        input_tokens = output_tokens = None
        if isinstance(usage, dict):
            input_tokens = usage.get("input_tokens")
            output_tokens = usage.get("output_tokens")
        get_quota_manager().record_request(
            provider_id, input_tokens=input_tokens, output_tokens=output_tokens
        )
        _QUOTA_STORE_WARNED.discard(provider_id)
    except QuotaStoreError:
        _warn_quota_store_once(
            provider_id,
            "Quota store unavailable; usage for %s was not saved.",
        )
    except Exception:
        pass


def _record_error(provider_id):
    """Record a transient provider failure for quota diagnostics."""
    if not provider_id:
        return
    try:
        from providers.quota import get_quota_manager
        get_quota_manager().record_error(provider_id)
        _QUOTA_STORE_WARNED.discard(provider_id)
    except QuotaStoreError:
        _warn_quota_store_once(
            provider_id,
            "Quota store unavailable; error for %s was not saved.",
        )
    except Exception:
        pass


def _local_only_mode():
    return bool(env_flag("ASH_LOCAL_ONLY"))


def _local_preferred():
    return bool(env_flag("ASH_PREFER_LOCAL"))


def _provider_stream(provider_obj, messages, *, model, temperature, max_tokens,
                     timeout):
    """Return an iterator of text deltas for one provider attempt.

    A provider may implement ``stream(self, messages, model=..., temperature=...,
    max_tokens=..., timeout=...)``; it must raise before yielding anything if
    it fails. A provider without ``stream`` is wrapped as a single-chunk
    generator around its one ``chat(...)`` call.
    """
    stream = getattr(provider_obj, "stream", None)
    if callable(stream):
        return stream(messages, model=model, temperature=temperature,
                      max_tokens=max_tokens, timeout=timeout)
    reply = provider_obj.chat(messages, model=model, temperature=temperature,
                               max_tokens=max_tokens, timeout=timeout)
    return iter([reply])


class LLMRouter:
    """Capability-aware provider router with fallback and quota accounting.

    Providers are filtered by actual availability, cooldown, capability
    match, quota exhaustion and privacy mode. The configured preference
    order is the primary policy; measured latency is the tie-break, and
    local providers are tried last unless local preference is enabled.
    """

    def __init__(self, priority=None, providers=None):
        self.priority = list(priority or _priority_from_env())
        self.cooldowns = _load_cooldowns()
        self._now = time.time
        self._latency = {}
        self._health = {}
        self._lock = threading.RLock()

        if providers is None:
            providers = _default_providers()
        self.providers = {p.name: p for p in providers}

    # ---- provider metadata -------------------------------------------
    @staticmethod
    def _info(name):
        try:
            return _provider_registry.get_provider(name)
        except Exception:  # noqa: BLE001 - metadata must not break chat
            return None

    def _privacy(self, name, provider=None):
        info = self._info(name)
        if info is not None:
            return info.privacy
        value = getattr(provider if provider is not None
                        else self.providers.get(name), "privacy", "public")
        return value if isinstance(value, str) else "public"

    def _capabilities(self, name, provider=None):
        info = self._info(name)
        if info is not None:
            return info.capabilities
        value = getattr(provider if provider is not None
                        else self.providers.get(name), "capabilities", None)
        return value if isinstance(value, dict) else {"chat": True}

    def _free_tier(self, name):
        info = self._info(name)
        return None if info is None else info.free_tier

    # ---- cooldown / quota --------------------------------------------
    def _quota_cooldown(self, name):
        try:
            from providers.quota import get_quota_manager
            return get_quota_manager().cooldown_remaining(name)
        except Exception:  # noqa: BLE001 - accounting must not break chat
            return 0

    def _quota_exhausted(self, name):
        try:
            from providers.quota import get_quota_manager
            from providers.registry import provider_limits
            return get_quota_manager().is_exhausted(name, provider_limits())
        except Exception:  # noqa: BLE001
            return False

    def _cooldown_remaining(self, name):
        """Seconds until the provider is usable again (legacy or quota)."""
        with self._lock:
            until = self.cooldowns.get(name, 0)
            legacy = int(until - self._now())
        if legacy > 0:
            return max(1, legacy)
        return self._quota_cooldown(name)

    def _in_cooldown(self, name):
        return self._cooldown_remaining(name) > 0

    def _cooldown(self, name, seconds):
        try:
            seconds = int(seconds)
        except (TypeError, ValueError):
            seconds = 300
        if seconds <= 0:
            return
        with self._lock:
            until = max(self.cooldowns.get(name, 0), self._now() + seconds)
            self.cooldowns[name] = until
            _save_cooldowns(self.cooldowns)

    def _paid_allowed(self):
        """Return whether paid providers may be used.

        ``ASH_ZERO_PAID_MODE=1`` always disables paid providers (zero-paid
        survival mode). Otherwise free-only is explicit
        (``ASH_FREE_ONLY=1``) or automatic when at least one free provider is
        available and ``ASH_FREE_ONLY`` is not ``0``. This prevents accidental
        paid spend while keeping legacy paid-only installations working.
        """
        if env_flag("ASH_ZERO_PAID_MODE") is True:
            return False
        raw = env_flag("ASH_FREE_ONLY")
        if raw is True:
            return False
        if raw is False:
            return True
        free_available = False
        for pid, provider in self.providers.items():
            info = self._info(pid)
            if info is None or info.free_tier is not True:
                continue
            try:
                if provider.is_available():
                    free_available = True
                    break
            except Exception:  # noqa: BLE001
                continue
        return not free_available

    def _eligible(self, name, provider, required_capabilities=None,
                  paid_allowed=True):
        try:
            if not provider.is_available():
                return False
        except Exception:  # noqa: BLE001 - a broken probe is not availability
            return False
        if self._in_cooldown(name):
            return False
        if _local_only_mode() and self._privacy(name, provider) != "local":
            return False
        if not paid_allowed and self._free_tier(name) is not True:
            return False
        if required_capabilities:
            caps = self._capabilities(name, provider)
            if not all(caps.get(cap) for cap in required_capabilities):
                return False
        return not self._quota_exhausted(name)

    def _rank(self, names):
        priority_index = {name: index for index, name in enumerate(self.priority)}
        local_first = _local_preferred()

        def key(name):
            info = self._info(name)
            local = 1 if info is not None and info.privacy == "local" else 0
            index = priority_index.get(name, len(priority_index))
            latency = self._latency.get(name, 0.0)
            if local_first:
                return (0 if local else 1, index, latency)
            return (index, local, latency)

        return sorted(names, key=key)

    def available(self, required_capabilities=None):
        """Return eligible provider ids in routing order.

        ``required_capabilities`` is an iterable of capability keys such as
        ``("chat", "system_prompt")``. Unknown providers are treated as
        chat-only.
        """
        result = []
        seen = set()
        paid_allowed = self._paid_allowed()
        for name in self.priority:
            provider = self.providers.get(name)
            if provider is None or name in seen:
                continue
            if not self._eligible(name, provider, required_capabilities,
                                  paid_allowed):
                continue
            result.append(name)
            seen.add(name)

        extras = [
            (name, provider) for name, provider in self.providers.items()
            if name not in seen and name not in self.priority
        ]
        # Providers outside the configured order come last; local servers
        # come after any remaining cloud extras.
        extras.sort(key=lambda item: (
            1 if self._privacy(item[0], item[1]) == "local" else 0
        ))
        for name, provider in extras:
            if not self._eligible(name, provider, required_capabilities,
                                  paid_allowed):
                continue
            result.append(name)

        return self._rank(result)

    def _call(self, name, provider_obj, messages, *, model, temperature,
              max_tokens, timeout):
        started = time.monotonic()
        result = provider_obj.chat(
            messages, model=model, temperature=temperature,
            max_tokens=max_tokens, timeout=timeout
        )
        elapsed = max(0.0, time.monotonic() - started)
        previous = self._latency.get(name)
        self._latency[name] = elapsed if previous is None else (
            0.7 * previous + 0.3 * elapsed
        )
        self._health[name] = "healthy"
        _record_success(name, _take_usage(name))
        return result

    def _open_stream(self, name, provider_obj, messages, *, model, temperature,
                     max_tokens, timeout):
        """Open the delta stream for one candidate attempt.

        Providers with a ``stream`` method use the module-level adapter
        helper. Providers without one keep going through ``_call`` (one
        ``chat(...)`` call, yielded as a single delta).
        """
        if callable(getattr(provider_obj, "stream", None)):
            stream = _provider_stream(
                provider_obj, messages, model=model, temperature=temperature,
                max_tokens=max_tokens, timeout=timeout,
            )
            return (stream if hasattr(stream, "__next__") else iter(stream)), False
        # ``_call`` already records the request in the quota manager.
        reply = self._call(
            name, provider_obj, messages, model=model, temperature=temperature,
            max_tokens=max_tokens, timeout=timeout,
        )
        return iter([reply]), True

    @staticmethod
    def _check_cancelled(cancel_event):
        if cancel_event is not None and cancel_event.is_set():
            raise ProviderError("request cancelled.")

    def _refusal_message(self, name, provider, required_capabilities,
                         paid_allowed):
        """Explain why an explicitly requested provider is not eligible."""
        try:
            available = provider.is_available()
        except Exception:  # noqa: BLE001 - a broken probe is not availability
            available = False
        if not available:
            env_key = getattr(provider, "env_key", None)
            if env_key:
                try:
                    has_key = bool(provider.api_key())
                except Exception:  # noqa: BLE001
                    has_key = False
                if not has_key:
                    return (
                        f"provider '{name}' is not available: missing {env_key}."
                    )
            return f"provider '{name}' is not available."
        if self._in_cooldown(name):
            remaining = self._cooldown_remaining(name)
            return (
                f"provider '{name}' is blocked by cooldown "
                f"({remaining}s remaining)."
            )
        if _local_only_mode() and self._privacy(name, provider) != "local":
            return f"provider '{name}' is blocked by local-only mode."
        if not paid_allowed and self._free_tier(name) is not True:
            return f"provider '{name}' is blocked by free-only mode."
        if required_capabilities:
            capabilities = self._capabilities(name, provider)
            missing = [cap for cap in required_capabilities
                       if not capabilities.get(cap)]
            if missing:
                return (
                    f"provider '{name}' is blocked by missing capabilities: "
                    f"{', '.join(missing)}."
                )
        if self._quota_exhausted(name):
            return f"provider '{name}' is blocked by an exhausted daily quota."
        return f"provider '{name}' is blocked by routing policy."

    def _note_failure(self, name, error):
        """Apply the shared failure policy to one provider call."""
        _take_usage(name)
        sanitized = sanitize_error(error)
        failure = classify_failure(error)
        logger.warning(
            "Provider %s failed (%s): %s", name, failure.kind, sanitized
        )
        self._health[name] = "degraded"
        if failure.kind == "rate_limit":
            delay = getattr(error, "retry_after", None)
            if delay is None:
                delay = failure.retry_after
            if delay is None:
                delay = failure.cooldown_seconds
            self._cooldown(name, clamp_cooldown(delay, default=300))
        elif failure.cooldown_seconds:
            self._cooldown(
                name, clamp_cooldown(failure.cooldown_seconds, default=60)
            )
        if failure.kind == "transient":
            _record_error(name)
        return failure, sanitized

    def chat(self, messages, *, model=None, temperature=DEFAULT_TEMPERATURE,
             max_tokens=DEFAULT_MAX_TOKENS, timeout=DEFAULT_TIMEOUT,
             provider=None, required_capabilities=None, cancel_event=None):
        self._check_cancelled(cancel_event)

        if provider is not None:
            provider_obj = self.providers.get(provider)
            if provider_obj is None:
                raise ProviderError(f"provider '{provider}' is unknown.")
            paid_allowed = self._paid_allowed()
            if not self._eligible(
                provider, provider_obj, required_capabilities, paid_allowed
            ):
                # Explicit selection is a request, not a policy override: it
                # must satisfy the same privacy, spend, cooldown, capability
                # and quota rules as automatic routing, and fail loudly.
                raise ProviderError(
                    self._refusal_message(
                        provider, provider_obj, required_capabilities,
                        paid_allowed,
                    )
                )
            try:
                return self._call(
                    provider, provider_obj, messages, model=model,
                    temperature=temperature, max_tokens=max_tokens,
                    timeout=timeout,
                )
            except Exception as error:
                self._note_failure(provider, error)
                raise

        candidates = self.available(required_capabilities)
        if not candidates:
            if _local_only_mode():
                raise ProviderError(
                    "No local AI provider is available in local-only mode. "
                    "Start Ollama or llama.cpp and try again."
                )
            raise ProviderError(
                "No providers are available. Configure an API key or start "
                "a local AI server."
            )

        errors = []
        tried = []
        for name in candidates:
            self._check_cancelled(cancel_event)
            provider_obj = self.providers.get(name)
            if provider_obj is None:
                continue
            tried.append(name)
            try:
                return self._call(
                    name, provider_obj, messages, model=model,
                    temperature=temperature, max_tokens=max_tokens,
                    timeout=timeout,
                )
            except Exception as error:  # noqa: BLE001 - fall back on any failure
                failure, sanitized = self._note_failure(name, error)
                errors.append(f"{name}: [{failure.kind}] {sanitized}")

        if errors:
            raise ProviderError(self._all_failed_message(errors, tried))
        raise ProviderError(
            "No providers are available. Configure an API key or start "
            "a local AI server."
        )

    def _all_failed_message(self, errors, tried):
        """Explain a total failure without claiming an untrue cause.

        The old text always said the local fallback was missing, even when a
        local server had been tried and had failed, and it asserted
        "(offline)" without knowing the network state.
        """
        detail = "All providers failed."
        if _local_only_mode():
            detail += " Local-only mode is on."
        else:
            local_tried = [
                name for name in tried
                if self.providers.get(name) is not None
                and self._privacy(name, self.providers[name]) == "local"
            ]
            if local_tried:
                detail += (" Local AI was tried too ("
                           + ", ".join(local_tried)
                           + "); see its error below.")
            else:
                detail += (" No local AI server (Ollama or llama.cpp) is "
                           "available to fall back to.")
        return detail + "\n" + "\n".join(errors)

    def chat_stream(self, messages, *, model=None, temperature=DEFAULT_TEMPERATURE,
                    max_tokens=DEFAULT_MAX_TOKENS, timeout=DEFAULT_TIMEOUT,
                    provider=None, required_capabilities=None, cancel_event=None):
        """Yield reply text deltas, falling back only before the first delta.

        Routing, eligibility, cooldown, quota and cancellation rules match
        ``chat()``. Once a candidate has yielded at least one delta, a later
        failure ends the stream with ``StreamInterrupted`` carrying the
        partial text; the next candidate is never tried after that.
        """
        self._check_cancelled(cancel_event)

        if provider is not None:
            provider_obj = self.providers.get(provider)
            if provider_obj is None:
                raise ProviderError(f"provider '{provider}' is unknown.")
            paid_allowed = self._paid_allowed()
            if not self._eligible(
                provider, provider_obj, required_capabilities, paid_allowed
            ):
                # Explicit selection is a request, not a policy override: it
                # must satisfy the same privacy, spend, cooldown, capability
                # and quota rules as automatic routing, and fail loudly.
                raise ProviderError(
                    self._refusal_message(
                        provider, provider_obj, required_capabilities,
                        paid_allowed,
                    )
                )
            candidates = [provider]
        else:
            candidates = self.available(required_capabilities)
            if not candidates:
                if _local_only_mode():
                    raise ProviderError(
                        "No local AI provider is available in local-only mode. "
                        "Start Ollama or llama.cpp and try again."
                    )
                raise ProviderError(
                    "No providers are available. Configure an API key or start "
                    "a local AI server."
                )

        errors = []
        tried = []
        for name in candidates:
            self._check_cancelled(cancel_event)
            provider_obj = self.providers.get(name)
            if provider_obj is None:
                continue
            tried.append(name)
            try:
                stream, already_recorded = self._open_stream(
                    name, provider_obj, messages, model=model,
                    temperature=temperature, max_tokens=max_tokens,
                    timeout=timeout,
                )
            except Exception as error:  # noqa: BLE001 - fall back before first delta
                failure, sanitized = self._note_failure(name, error)
                errors.append(f"{name}: [{failure.kind}] {sanitized}")
                continue

            deltas = []
            failed = False
            if hasattr(stream, "__next__"):
                iterator = stream
            else:
                iterator = iter(stream)
            while True:
                # Cancel is checked before pulling the next delta from the
                # current candidate.
                if cancel_event is not None and cancel_event.is_set():
                    if deltas:
                        raise StreamInterrupted(
                            partial="".join(deltas), provider=name,
                            error=ProviderError("request cancelled."),
                        )
                    raise ProviderError("request cancelled.")
                try:
                    delta = next(iterator)
                except StopIteration:
                    break
                except Exception as error:  # noqa: BLE001
                    if deltas:
                        raise StreamInterrupted(
                            partial="".join(deltas), provider=name,
                            error=error,
                        )
                    failure, sanitized = self._note_failure(name, error)
                    errors.append(f"{name}: [{failure.kind}] {sanitized}")
                    failed = True
                    break
                deltas.append(delta)
                yield delta

            if deltas:
                # The candidate produced deltas and finished normally:
                # record the attempt and stop the stream here. Providers
                # without a native stream were already recorded by _call.
                self._health[name] = "healthy"
                if not already_recorded:
                    _record_success(name, _take_usage(name))
                return
            if not failed:
                # A provider that was available but streamed no content is an
                # invalid response, not a missing provider: say so instead of
                # falling through to "No providers are available".
                self._note_failure(
                    name,
                    ProviderError(f"{name}: empty response (the stream ended "
                                  "without any content)."),
                )
                errors.append(
                    f"{name}: [invalid_response] empty response (the stream "
                    "ended without any content)."
                )
            # No delta from this candidate: fall back to the next candidate.

        if errors:
            raise ProviderError(self._all_failed_message(errors, tried))
        raise ProviderError(
            "No providers are available. Configure an API key or start "
            "a local AI server."
        )

    def _quota_store_error(self):
        try:
            from providers.quota import quota_store_error
            return quota_store_error()
        except Exception:  # noqa: BLE001 - diagnostics must never break status
            return None

    def _quota_store_last_error(self):
        try:
            from providers.quota import quota_store_last_error
            return quota_store_last_error()
        except Exception:  # noqa: BLE001 - diagnostics must never break status
            return None

    def status(self):
        result = {}
        for name, provider in self.providers.items():
            privacy = self._privacy(name, provider)
            try:
                available = provider.is_available()
            except Exception:  # noqa: BLE001
                available = False
            info = self._info(name)
            quota = {}
            try:
                from providers.quota import get_quota_manager
                entry = get_quota_manager().usage(name)
                quota = {
                    "daily_requests": entry.get("daily_requests", 0),
                    "input_tokens": entry.get("input_tokens", 0),
                    "output_tokens": entry.get("output_tokens", 0),
                    "rate_limit_responses": entry.get("rate_limit_responses", 0),
                    "last_success": entry.get("last_success"),
                }
            except Exception:  # noqa: BLE001 - status must never fail
                pass
            result[name] = {
                "available": available,
                "in_cooldown": self._in_cooldown(name),
                "cooldown_remaining": self._cooldown_remaining(name),
                "privacy": privacy,
                "free_tier": None if info is None else info.free_tier,
                "health": self._health.get(
                    name, None if info is None else info.health_status
                ),
                "latency_ms": int(self._latency.get(name, 0.0) * 1000),
                "quota": quota,
                "quota_store_error": None,
                "quota_store_last_error": None,
            }
        # Read the store state after the usage lookups above, which may perform
        # the read that discovers an unreadable/corrupt store.
        quota_store_error = self._quota_store_error()
        quota_store_last_error = self._quota_store_last_error()
        for entry in result.values():
            entry["quota_store_error"] = quota_store_error
            entry["quota_store_last_error"] = quota_store_last_error
        return result


def _priority_from_env():
    raw = os.getenv("LLM_PROVIDER_PRIORITY", "").strip()
    if raw:
        return [item.strip().lower() for item in raw.split(",") if item.strip()]
    return list(DEFAULT_PRIORITY)


def _default_providers():
    return [
        OpenAIProvider(),
        AnthropicProvider(),
        GeminiProvider(),
        PerplexityProvider(),
        DeepSeekProvider(),
        GroqProvider(),
        OpenRouterProvider(),
        SambaNovaProvider(),
        CloudflareWorkersAIProvider(),
        OllamaProvider(),
        LlamaCppProvider(),
    ]


_router = None


def get_router():
    global _router
    if _router is None:
        _router = LLMRouter()
    return _router


def chat(messages, **kwargs):
    return get_router().chat(messages, **kwargs)


def chat_stream(messages, **kwargs):
    return get_router().chat_stream(messages, **kwargs)


def available_providers(required_capabilities=None):
    return get_router().available(required_capabilities)


def provider_status():
    return get_router().status()


def classify_error(exc):
    """Classify an exception as configuration, provider or execution error."""
    text = sanitize_error(exc).lower()
    if any(token in text for token in ("missing", "api key", "not configured", "no providers", "not available", "blocked by")):
        return "configuration"
    # Permanent HTTP 4xx responses are request/configuration faults, not
    # transient provider outages. Reporting them as "provider" hid bad keys,
    # model names and quota/permission errors behind a cooldown narrative.
    if "http 4" in text and "429" not in text:
        return "configuration"
    if any(token in text for token in (
        "rate limited", "network", "timeout", "timed out", "connection",
        "server error", "http 5", "429", "provider",
    )):
        return "provider"
    return "execution"


@dataclass(frozen=True)
class ProviderFailure:
    """Typed provider failure with explicit retry and cooldown policy."""

    message: str
    kind: str
    retryable: bool
    safe_to_retry: bool
    cooldown_seconds: int
    retry_after: int | None = None


def classify_failure(exc) -> ProviderFailure:
    """Turn a provider exception into an explicit, testable failure contract.

    Kinds:
      - configuration: bad key/model/quota/permission; do not retry or cool down.
      - rate_limit: retry later with a longer cooldown.
      - transient: network/timeout/5xx; retry with a short cooldown.
      - invalid_response: malformed output; no cooldown, no duplicate side effect.
    """
    text = sanitize_error(exc).lower()
    if any(token in text for token in (
        "missing", "api key", "not configured", "no providers", "not available",
        "blocked by",
    )) or ("http 4" in text and "429" not in text):
        return ProviderFailure(text, "configuration", False, False, 0)
    if "rate limited" in text or "429" in text:
        hint = getattr(exc, "retry_after", None)
        seconds = clamp_cooldown(hint, default=300)
        return ProviderFailure(
            text, "rate_limit", True, True, seconds, retry_after=seconds
        )
    if any(token in text for token in (
        "network error", "timeout", "timed out", "connection",
        "server error", "http 5",
    )):
        hint = getattr(exc, "retry_after", None)
        seconds = clamp_cooldown(hint, default=60)
        return ProviderFailure(
            text, "transient", True, True, seconds,
            retry_after=seconds,
        )
    return ProviderFailure(text, "invalid_response", True, False, 0)


def _cooldown_seconds_for(error):
    """Backward-compatible cooldown lookup backed by the typed contract."""
    return classify_failure(error).cooldown_seconds


# ---------------------------------------------------------------------------
# Local AI resource helpers (additive, advisory only).
#
# These are read-only, never start a server, never download a model and never
# change routing. They feed the admin control centre and optional local
# model selection; unset env vars leave behaviour unchanged.
# ---------------------------------------------------------------------------

def _env_positive_int(name):
    """Parse a positive-integer env var; warn+ignore invalid, never assume set."""
    raw = os.getenv(name)
    if raw is None:
        return None
    value = raw.strip()
    if not value:
        return None
    try:
        parsed = int(value)
    except ValueError:
        logger.warning("Ignoring invalid integer env %s=%r.", name, raw)
        return None
    if parsed <= 0:
        logger.warning("Ignoring non-positive integer env %s=%r.", name, raw)
        return None
    return parsed


def local_max_ram_mb():
    """Return ``ASH_LOCAL_MAX_RAM_MB`` MiB cap, or ``None`` when unset/invalid."""
    return _env_positive_int("ASH_LOCAL_MAX_RAM_MB")


def local_preferred_model():
    """Return ``ASH_LOCAL_MODEL``, or ``None`` when unset."""
    value = os.getenv("ASH_LOCAL_MODEL", "").strip()
    return value or None


def _read_meminfo(path=Path("/proc/meminfo")):
    """Parse a meminfo file (default ``/proc/meminfo`` on Linux).

    Returns ``{}`` when the file is missing or unreadable. The path parameter
    exists only so the parser can be tested without touching the host.
    """
    info = {}
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if ":" not in line:
                continue
            key, _, val = line.partition(":")
            key = key.strip()
            first = val.split()[0] if val.split() else "0"
            num = "".join(ch for ch in first if ch.isdigit())
            try:
                info[key] = int(num) if num else None
            except ValueError:
                info[key] = None
    except OSError:
        return {}
    return info


def local_resource_snapshot():
    """Read-only snapshot of local RAM for the admin control centre.

    Reads ``/proc/meminfo`` on Linux only; degrades gracefully (all ``None``)
    on other platforms or when the file is unreadable. Never starts a server
    and never downloads a model.
    """
    meminfo = _read_meminfo()
    total = meminfo.get("MemTotal")
    avail = meminfo.get("MemAvailable")
    return {
        "platform": platform.system(),
        "mem_total_kb": total,
        "mem_available_kb": avail,
        "mem_total_gb": round(total / (1024 * 1024), 2) if total else None,
        "mem_available_gb": round(avail / (1024 * 1024), 2) if avail else None,
    }


def _model_params_billions(name):
    """Estimate parameter count (billions) from a model name, else None."""
    match = re.search(r"(\d+(?:\.\d+)?)\s*[bB]", name)
    if not match:
        return None
    return float(match.group(1))


def _estimated_ram_mb(params_billions):
    """4-bit GGUF RAM estimate in MiB (~0.62 bytes/param + overhead)."""
    if params_billions is None:
        return None
    return max(256, int(params_billions * 1024 * 0.62) + 512)


def ram_aware_model(models, max_ram_mb=None):
    """Advisory: largest local model whose estimated RAM fits ``max_ram_mb``.

    Returns ``None`` when ``max_ram_mb`` is unset or nothing fits. Advisory
    only: does not start a server, download a model, or change routing.
    """
    if max_ram_mb is None:
        return None
    fits = []
    for name in models:
        ram = _estimated_ram_mb(_model_params_billions(name))
        if ram is not None and ram <= max_ram_mb:
            fits.append((ram, name))
    if not fits:
        return None
    fits.sort(key=lambda item: item[0], reverse=True)
    return fits[0][1]


# Backward/alternate names.
classify_provider_error = classify_error
error_type = classify_error
diagnose_error = classify_error
