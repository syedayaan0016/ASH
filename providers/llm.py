"""Multi-provider LLM client for ASH.

Supports the providers ASH can use for planning, code generation and review:

    OpenAI (ChatGPT), Anthropic (Claude), Google (Gemini), Perplexity,
    DeepSeek, Groq, OpenRouter and a local Ollama instance.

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

import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import requests
from dotenv import load_dotenv

# Neutral, self-contained project root (do not depend on automation.safety).
PROJECT_ROOT = Path(__file__).resolve().parents[1]

load_dotenv(PROJECT_ROOT / ".env")

STATE_DIR = PROJECT_ROOT / "automation" / "state"
COOLDOWN_FILE = STATE_DIR / "llm_cooldowns.json"

logger = logging.getLogger("ash.providers.llm")

DEFAULT_TIMEOUT = 60
DEFAULT_TEMPERATURE = 0.2
DEFAULT_MAX_TOKENS = 2048
OLLAMA_AVAILABILITY_TTL = 30

# Free/low-cost providers first, paid providers last.
DEFAULT_PRIORITY = [
    "groq",
    "gemini",
    "openrouter",
    "deepseek",
    "ollama",
    "perplexity",
    "openai",
    "anthropic",
]


class ProviderError(Exception):
    """Raised when a provider cannot produce a response."""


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
    _re.compile(r"gsk_[A-Za-z0-9]+"),
    _re.compile(r"sk-[A-Za-z0-9]+"),
    _re.compile(r"AIza[A-Za-z0-9_-]+"),
    _re.compile(r"Bearer\s+\S+", _re.IGNORECASE),
    _re.compile(r"api[_-]?key\s*[:=]\s*\S+", _re.IGNORECASE),
    _re.compile(r"(?:[?&]key=)[^&\s]+", _re.IGNORECASE),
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
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        COOLDOWN_FILE.write_text(
            json.dumps(cooldowns, indent=2), encoding="utf-8"
        )
    except OSError:
        pass


class _OpenAICompatible:
    """Base adapter for OpenAI-style chat/completions endpoints."""

    def __init__(self, name, env_key, base_url, default_model, extra_headers=None):
        self.name = name
        self.env_key = env_key
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model
        self.extra_headers = extra_headers or {}

    def api_key(self):
        return os.getenv(self.env_key, "").strip()

    def is_available(self):
        return bool(self.api_key())

    def chat(self, messages, model=None, temperature=DEFAULT_TEMPERATURE,
             max_tokens=DEFAULT_MAX_TOKENS, timeout=DEFAULT_TIMEOUT):
        key = self.api_key()
        if not key:
            raise ProviderError(f"{self.name}: missing {self.env_key}.")

        model = model or self.default_model
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        headers.update(self.extra_headers)

        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        response = _request_with_retry(
            "POST", url, headers=headers, json=payload, timeout=timeout
        )
        data = response.json()
        choices = data.get("choices", [])
        if not choices:
            raise ProviderError(f"{self.name}: no choices returned.")
        message = choices[0].get("message", {})
        text = (message.get("content") or "").strip()
        if not text:
            raise ProviderError(f"{self.name}: empty response.")
        return text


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
            "POST", url, headers=headers, json=payload, timeout=timeout
        )
        data = response.json()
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
            json=payload, timeout=timeout
        )
        data = response.json()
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
            response = requests.get(f"{host}/api/tags", timeout=3)
            available = response.status_code == 200
        except requests.RequestException:
            available = False

        self._availability_cache = (now, available)
        return available

    def chat(self, messages, model=None, temperature=DEFAULT_TEMPERATURE,
             max_tokens=DEFAULT_MAX_TOKENS, timeout=DEFAULT_TIMEOUT):
        host = self.api_key()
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
            json=payload, timeout=timeout
        )
        data = response.json()
        message = data.get("message", {})
        text = (message.get("content") or "").strip()
        if not text:
            raise ProviderError("ollama: empty response.")
        return text


def _request_with_retry(method, url, *, headers=None, json=None, timeout=DEFAULT_TIMEOUT,
                        max_attempts=3):
    last_error = None
    for attempt in range(max_attempts):
        try:
            response = requests.request(
                method, url, headers=headers, json=json, timeout=timeout
            )
        except requests.RequestException as error:
            last_error = ProviderError(f"network error: {error}")
            if attempt < max_attempts - 1:
                time.sleep(2 ** attempt)
            continue

        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            delay = int(retry_after) if retry_after and retry_after.isdigit() else 2 ** attempt
            last_error = ProviderError(f"rate limited (HTTP 429).")
            if attempt < max_attempts - 1:
                time.sleep(min(delay, 30))
            continue

        if 500 <= response.status_code < 600:
            last_error = ProviderError(f"server error (HTTP {response.status_code}).")
            if attempt < max_attempts - 1:
                time.sleep(2 ** attempt)
            continue

        if not response.ok:
            try:
                detail = response.json()
            except ValueError:
                detail = response.text[:300]
            raise ProviderError(
                f"HTTP {response.status_code}: {detail}"
            )

        return response

    raise last_error or ProviderError("request failed after retries.")


# (Retry/parsing for OpenAI-compatible providers is inlined in _OpenAICompatible.chat.)




class LLMRouter:
    """Try providers in priority order with cooldown tracking."""

    def __init__(self, priority=None, providers=None):
        self.priority = list(priority or _priority_from_env())
        self.cooldowns = _load_cooldowns()
        self._now = time.time

        if providers is None:
            providers = _default_providers()
        self.providers = {p.name: p for p in providers}

    def _in_cooldown(self, name):
        until = self.cooldowns.get(name, 0)
        return until > self._now()

    def _cooldown(self, name, seconds):
        self.cooldowns[name] = self._now() + seconds
        _save_cooldowns(self.cooldowns)

    def available(self):
        result = []
        for name in self.priority:
            provider = self.providers.get(name)
            if provider is None:
                continue
            if not provider.is_available():
                continue
            if self._in_cooldown(name):
                continue
            result.append(name)
        for name, provider in self.providers.items():
            if name in self.priority:
                continue
            if not provider.is_available() or self._in_cooldown(name):
                continue
            result.append(name)
        return result

    def chat(self, messages, *, model=None, temperature=DEFAULT_TEMPERATURE,
             max_tokens=DEFAULT_MAX_TOKENS, timeout=DEFAULT_TIMEOUT,
             provider=None):
        if provider is not None:
            provider_obj = self.providers.get(provider)
            if provider_obj is None:
                raise ProviderError(f"provider '{provider}' is unknown.")
            if not provider_obj.is_available():
                env_key = getattr(provider_obj, "env_key", None)
                if env_key and not getattr(provider_obj, "api_key", lambda: "")():
                    raise ProviderError(
                        f"provider '{provider}' is not available: missing {env_key}."
                    )
                raise ProviderError(f"provider '{provider}' is not available.")
            return provider_obj.chat(
                messages, model=model, temperature=temperature,
                max_tokens=max_tokens, timeout=timeout
            )

        errors = []
        for name in self.available():
            provider_obj = self.providers[name]
            try:
                return provider_obj.chat(
                    messages, model=model, temperature=temperature,
                    max_tokens=max_tokens, timeout=timeout
                )
            except Exception as error:  # noqa: BLE001 - fall back on any failure
                sanitized = sanitize_error(error)
                failure = classify_failure(error)
                errors.append(f"{name}: [{failure.kind}] {sanitized}")
                logger.warning(
                    "Provider %s failed (%s): %s", name, failure.kind, sanitized
                )
                if failure.cooldown_seconds:
                    self._cooldown(name, failure.cooldown_seconds)

        raise ProviderError(
            "All providers failed.\n" + "\n".join(errors)
            if errors else "No providers are available. Configure an API key."
        )

    def status(self):
        now = self._now()
        result = {}
        for name, provider in self.providers.items():
            result[name] = {
                "available": provider.is_available(),
                "in_cooldown": self.cooldowns.get(name, 0) > now,
                "cooldown_remaining": max(
                    0, int(self.cooldowns.get(name, 0) - now)
                ),
            }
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
        OllamaProvider(),
    ]


_router = None


def get_router():
    global _router
    if _router is None:
        _router = LLMRouter()
    return _router


def chat(messages, **kwargs):
    return get_router().chat(messages, **kwargs)


def available_providers():
    return get_router().available()


def provider_status():
    return get_router().status()


def classify_error(exc):
    """Classify an exception as configuration, provider or execution error."""
    text = sanitize_error(exc).lower()
    if any(token in text for token in ("missing", "api key", "not configured", "no providers", "not available")):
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
        "missing", "api key", "not configured", "no providers", "not available"
    )) or ("http 4" in text and "429" not in text):
        return ProviderFailure(text, "configuration", False, False, 0)
    if "rate limited" in text or "429" in text:
        return ProviderFailure(text, "rate_limit", True, True, 300)
    if any(token in text for token in (
        "network error", "timeout", "timed out", "connection",
        "server error", "http 5",
    )):
        return ProviderFailure(text, "transient", True, True, 60)
    return ProviderFailure(text, "invalid_response", True, False, 0)


def _cooldown_seconds_for(error):
    """Backward-compatible cooldown lookup backed by the typed contract."""
    return classify_failure(error).cooldown_seconds


# Backward/alternate names.
classify_provider_error = classify_error
error_type = classify_error
diagnose_error = classify_error
