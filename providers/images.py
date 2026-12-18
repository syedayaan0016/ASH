"""Image generation adapters (OpenAI, Cloudflare Workers AI, Pollinations).

Uses the existing ``requests`` dependency. Secrets are read from the
environment, never logged or returned. Provider content rules remain in
force; ASH does not bypass them.
"""
from __future__ import annotations

import base64
import binascii
import os
import time
import uuid
from pathlib import Path
from urllib.parse import quote

import requests

from providers import capabilities
from providers.llm import sanitize_error
from providers.registry import env_flag

OPENAI_IMAGES_API = "https://api.openai.com/v1/images/generations"
CLOUDFLARE_API = (
    "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/"
    "@cf/black-forest-labs/flux-1-schnell"
)
POLLINATIONS_API = "https://image.pollinations.ai/prompt/{prompt}"
GEMINI_IMAGE_API = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)
TIMEOUT = 60
MAX_IMAGE_BYTES = 20 * 1024 * 1024
PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "generated"
POLLINATIONS_INTERVAL = 45
_LAST_POLLINATIONS = 0.0


class ImageError(Exception):
    """Safe, secret-free image generation failure."""


def _env(name, default=""):
    return os.getenv(name, default).strip()


def _safe_prompt(prompt):
    if not isinstance(prompt, str) or not prompt.strip():
        raise ImageError("Prompt cannot be empty.")
    return prompt.strip()[:2000]


def _validate_size(provider, size):
    info = capabilities.CAPABILITIES.get(provider, {})
    if size not in info.get("sizes", ()):
        raise ImageError(f"Unsupported {provider} image size: {str(size)[:40]}")
    return size


def _extension(raw):
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if raw.startswith(b"\xff\xd8"):
        return "jpg"
    raise ImageError("Provider returned an unsupported image type.")


def _save(raw, provider, path=None):
    if not isinstance(raw, (bytes, bytearray)) or not raw:
        raise ImageError("Provider returned an empty image.")
    if len(raw) > MAX_IMAGE_BYTES:
        raise ImageError("Provider image exceeds the 20 MiB size limit.")
    extension = _extension(raw)
    destination = Path(path) if path is not None else (
        OUTPUT_DIR / f"ash-{provider}-{int(time.time())}-{uuid.uuid4().hex[:8]}.{extension}"
    )
    destination.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(destination.parent, 0o700)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(destination, flags, 0o600)
    os.fchmod(descriptor, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        output.write(raw)
    return {
        "provider": provider,
        "path": str(destination.relative_to(PROJECT_ROOT))
        if str(destination).startswith(str(PROJECT_ROOT)) else str(destination),
        "bytes": len(raw),
        "format": extension,
    }


def _decode_b64(encoded):
    if "," in encoded[:64] and encoded.strip().startswith("data:"):
        encoded = encoded.split(",", 1)[1]
    try:
        return base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ImageError("Provider returned invalid image data") from error


def _api_error(response, provider):
    try:
        data = response.json() if response.content else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    errors = data.get("errors")
    if isinstance(errors, list) and errors:
        detail = errors[0].get("message", "request failed")
    else:
        detail = data.get("error", {})
        detail = detail.get("message") if isinstance(detail, dict) else detail
    raise ImageError(f"{provider}: " + sanitize_error(detail or "request failed"))


def _generate_openai(prompt, size, quality, path):
    key = _env("OPENAI_API_KEY")
    if not key:
        raise ImageError("OPENAI_API_KEY is not configured.")
    model = _env("OPENAI_IMAGE_MODEL", "gpt-image-1") or "gpt-image-1"
    try:
        response = requests.post(
            OPENAI_IMAGES_API,
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": model, "prompt": prompt, "size": size, "n": 1,
                "quality": quality if quality in ("low", "medium", "high", "auto")
                else "auto",
            },
            timeout=TIMEOUT,
        )
    except requests.RequestException as error:
        raise ImageError(sanitize_error(error)) from error
    if response.status_code >= 400:
        _api_error(response, "openai")
    try:
        data = response.json() if response.content else {}
    except ValueError as error:
        raise ImageError("openai: invalid response") from error
    items = data.get("data", []) if isinstance(data, dict) else []
    if not items or not items[0].get("b64_json"):
        raise ImageError("openai: no inline image data returned.")
    result = _save(_decode_b64(items[0]["b64_json"]), "openai", path)
    result.update(model=model, size=size, live=True)
    return result


def _cloudflare_account():
    account = _env("CLOUDFLARE_ACCOUNT_ID")
    if not account:
        return ""
    # Cloudflare account IDs are hex-like identifiers; reject path-breaking input.
    if not all(ch.isalnum() or ch in "-_" for ch in account) or len(account) > 128:
        raise ImageError("cloudflare: CLOUDFLARE_ACCOUNT_ID is invalid.")
    return account


def _cloudflare_token():
    return (_env("CLOUDFLARE_API_TOKEN")
            or _env("CLOUDFLARE_WORKERS_AI_API_KEY"))


def _generate_cloudflare(prompt, size, path):
    account = _cloudflare_account()
    token = _cloudflare_token()
    if not account or not token:
        raise ImageError(
            "Cloudflare image generation is not configured: needs CLOUDFLARE_ACCOUNT_ID and "
            "CLOUDFLARE_API_TOKEN (or CLOUDFLARE_WORKERS_AI_API_KEY)."
        )
    width, height = (int(part) for part in size.split("x"))
    try:
        response = requests.post(
            CLOUDFLARE_API.format(account=quote(account, safe="")),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json={"prompt": prompt, "width": width, "height": height,
                  "num_steps": 4},
            timeout=TIMEOUT,
        )
    except requests.RequestException as error:
        raise ImageError(sanitize_error(error)) from error
    if response.status_code >= 400:
        _api_error(response, "cloudflare")
    try:
        data = response.json() if response.content else {}
    except ValueError as error:
        raise ImageError("cloudflare: invalid response") from error
    result_payload = data.get("result") if isinstance(data, dict) else None
    encoded = None
    if isinstance(result_payload, dict):
        encoded = result_payload.get("image")
    elif isinstance(result_payload, str):
        encoded = result_payload
    if not encoded:
        # Some Workers AI responses may include an image in a different key.
        if isinstance(result_payload, dict):
            for value in result_payload.values():
                if isinstance(value, str) and len(value) > 100:
                    encoded = value
                    break
    if not encoded:
        raise ImageError("cloudflare: no image data returned.")
    result = _save(_decode_b64(encoded), "cloudflare", path)
    result.update(model="flux-1-schnell", size=size, live=True)
    return result


def _generate_pollinations(prompt, size, path):
    global _LAST_POLLINATIONS
    wait = POLLINATIONS_INTERVAL - (time.monotonic() - _LAST_POLLINATIONS)
    if _LAST_POLLINATIONS and wait > 0:
        raise ImageError(
            f"pollinations: free tier allows one image per 45s; retry in {int(wait) + 1}s"
        )
    width, height = (int(part) for part in size.split("x"))
    url = POLLINATIONS_API.format(prompt=quote(prompt)) + f"?width={width}&height={height}"
    try:
        response = requests.get(url, timeout=TIMEOUT)
    except requests.RequestException as error:
        raise ImageError(sanitize_error(error)) from error
    if response.status_code >= 400:
        raise ImageError(f"pollinations: HTTP {response.status_code}")
    result = _save(response.content, "pollinations", path)
    _LAST_POLLINATIONS = time.monotonic()
    result.update(model="Sana", size=size, live=False)
    return result


def _generate_gemini(prompt, size, path):
    key = _env("GEMINI_API_KEY")
    if not key:
        raise ImageError("GEMINI_API_KEY is not configured.")
    model = _env("GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image") or "gemini-2.5-flash-image"
    width, height = (int(part) for part in size.split("x"))
    orientation = (
        "square" if width == height else "portrait" if height > width else "landscape"
    )
    aspect = f"{width}x{height}"
    payload = {
        "contents": [{"role": "user", "parts": [{
            "text": (
                f"Generate a {orientation} image ({aspect}). "
                f"Return only the image. Prompt: {prompt}"
            ),
        }]}],
        "generationConfig": {
            "responseModalities": ["TEXT", "IMAGE"],
            "imageConfig": {"aspectRatio": "1:1" if width == height else ("3:4" if height > width else "4:3")},
        },
    }
    try:
        response = requests.post(
            GEMINI_IMAGE_API.format(model=quote(model, safe="")),
            headers={
                "x-goog-api-key": key,
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=TIMEOUT,
        )
    except requests.RequestException as error:
        raise ImageError(sanitize_error(error)) from error
    if response.status_code >= 400:
        _api_error(response, "gemini")
    try:
        data = response.json() if response.content else {}
    except ValueError as error:
        raise ImageError("gemini: invalid response") from error
    candidates = data.get("candidates", []) if isinstance(data, dict) else []
    parts = (candidates[0].get("content", {}) or {}).get("parts", []) if candidates else []
    for part in parts:
        inline = part.get("inlineData") or part.get("inline_data") or {}
        encoded = inline.get("data")
        if encoded:
            result = _save(_decode_b64(encoded), "gemini", path)
            result.update(model=model, size=size, live=False)
            return result
    # Surface a safe refusal/finish reason when present.
    reason = ""
    if candidates:
        reason = str(candidates[0].get("finishReason") or "")[:80]
    detail = f" ({reason})" if reason else ""
    raise ImageError("gemini: no image data returned" + detail + ".")


def generate_image(prompt, size="1024x1024", quality="auto", provider=None,
                   path=None):
    """Generate an image, save it locally and record private local metadata."""
    if env_flag("ASH_LOCAL_ONLY"):
        # Every image adapter is a cloud service; local-only forbids egress.
        raise ImageError(
            "Image generation is blocked by local-only mode: "
            "no local image provider is available."
        )
    providers = {item["id"] for item in capabilities.image_providers()}
    if not providers:
        raise ImageError("No image provider is configured.")
    provider = (provider or _env("ASH_IMAGE_PROVIDER") or "openai").lower()
    if provider not in providers:
        raise ImageError(f"Unknown image provider: {provider}")
    if provider == "openai" and env_flag("ASH_FREE_ONLY"):
        raise ImageError(
            "Image generation with OpenAI is blocked by free-only mode."
        )
    prompt = _safe_prompt(prompt)
    size = _validate_size(provider, size)
    if provider == "openai":
        result = _generate_openai(prompt, size, quality, path)
    elif provider == "cloudflare":
        result = _generate_cloudflare(prompt, size, path)
    elif provider == "gemini":
        result = _generate_gemini(prompt, size, path)
    else:
        result = _generate_pollinations(prompt, size, path)
    from providers import image_history
    try:
        result["history_id"] = image_history.record_image(
            prompt, result, output_dir=OUTPUT_DIR, project_root=PROJECT_ROOT,
        )
        result["history_saved"] = True
    except (OSError, ValueError, image_history.ImageHistoryError):
        # The generated file remains usable even if local history is unavailable.
        result["history_saved"] = False
    return result
