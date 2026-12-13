"""Image generation through OpenAI Images (hosted, paid).

Uses the existing ``requests`` dependency. The API key is read from the
environment, never logged or returned. Content restrictions belong to the
provider and are never bypassed.
"""
from __future__ import annotations

import base64
import binascii
import os
import re
import time
import uuid
from pathlib import Path

import requests

from providers import capabilities
from providers.llm import sanitize_error

IMAGES_API = "https://api.openai.com/v1/images/generations"
TIMEOUT = 60
PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "generated"
SAFE_NAME = re.compile(r"^[A-Za-z0-9_-]+$")


class ImageError(Exception):
    """Safe, secret-free image generation failure."""


def _env(name, default=""):
    return os.getenv(name, default).strip()


def _safe_prompt(prompt):
    if not isinstance(prompt, str) or not prompt.strip():
        raise ImageError("Prompt cannot be empty.")
    text = prompt.strip()[:2000]
    # Never pretend provider-side restrictions can be bypassed.
    return text


def _validate_size(size):
    provider = capabilities.CAPABILITIES["openai"]
    if size not in provider["sizes"]:
        raise ImageError("Unsupported image size: " + str(size)[:40])
    return size


def generate_image(prompt, size="1024x1024", quality="standard", path=None):
    """Generate one image and save it locally. Returns safe metadata."""
    if not capabilities.image_providers():
        raise ImageError("No image provider is configured.")
    key = _env("OPENAI_API_KEY")
    if not key:
        raise ImageError("OPENAI_API_KEY is not configured.")
    prompt = _safe_prompt(prompt)
    size = _validate_size(size)
    model = _env("OPENAI_IMAGE_MODEL", "gpt-image-1") or "gpt-image-1"

    try:
        response = requests.post(
            IMAGES_API,
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": model,
                "prompt": prompt,
                "size": size,
                "n": 1,
                "quality": quality if quality in ("standard", "high") else "standard",
            },
            timeout=TIMEOUT,
        )
    except requests.RequestException as error:
        raise ImageError(sanitize_error(error)) from error

    try:
        data = response.json() if response.content else {}
    except ValueError as error:
        raise ImageError("Image provider returned an invalid response") from error
    if response.status_code >= 400:
        detail = data.get("error", {}) if isinstance(data, dict) else {}
        raise ImageError("openai: " + sanitize_error(
            detail.get("message", "image request failed")
        ))
    items = data.get("data", []) if isinstance(data, dict) else []
    if not items:
        raise ImageError("Image provider returned no image.")
    encoded = items[0].get("b64_json")
    if not encoded:
        raise ImageError("Image provider returned no inline image data.")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ImageError("Image provider returned invalid image data") from error
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ImageError("Image provider returned an unsupported file type.")

    destination = Path(path) if path is not None else (
        OUTPUT_DIR / f"ash-{int(time.time())}-{uuid.uuid4().hex[:8]}.png"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(raw)
    return {
        "provider": "openai",
        "model": model,
        "size": size,
        "path": str(destination.relative_to(PROJECT_ROOT))
        if str(destination).startswith(str(PROJECT_ROOT)) else str(destination),
        "bytes": len(raw),
        "live": True,
    }
