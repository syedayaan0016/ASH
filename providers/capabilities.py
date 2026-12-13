"""Declarative provider capabilities.

Capabilities are explicit and conservative: a provider is listed only when
an adapter actually exists. ASH never claims support it cannot deliver.
"""
from __future__ import annotations

import os

CAPABILITIES = {
    "openai": {
        "name": "OpenAI Images",
        "chat": True,
        "image_generation": True,
        "requires_key": "OPENAI_API_KEY",
        "cost": "paid",
        "sizes": ("1024x1024", "1024x1536", "1536x1024"),
        "model_env": "OPENAI_IMAGE_MODEL",
        "limitations": (
            "Paid API; subject to OpenAI content policy. Images are saved "
            "locally and never sent to third parties by ASH."
        ),
    },
    "groq": {"name": "Groq", "chat": True, "image_generation": False,
             "requires_key": "GROQ_API_KEY", "cost": "free tier"},
    "gemini": {"name": "Gemini", "chat": True, "image_generation": False,
               "requires_key": "GEMINI_API_KEY", "cost": "free tier"},
    "anthropic": {"name": "Anthropic", "chat": True, "image_generation": False,
                  "requires_key": "ANTHROPIC_API_KEY", "cost": "paid"},
    "openrouter": {"name": "OpenRouter", "chat": True, "image_generation": False,
                   "requires_key": "OPENROUTER_API_KEY", "cost": "varies"},
    "deepseek": {"name": "DeepSeek", "chat": True, "image_generation": False,
                 "requires_key": "DEEPSEEK_API_KEY", "cost": "free tier"},
    "perplexity": {"name": "Perplexity", "chat": True, "image_generation": False,
                   "requires_key": "PERPLEXITY_API_KEY", "cost": "free tier"},
    "ollama": {"name": "Ollama", "chat": True, "image_generation": False,
               "requires_key": "OLLAMA_HOST", "cost": "local"},
    "stripe": {"name": "Stripe", "chat": False, "image_generation": False,
               "requires_key": "", "cost": "payments only"},
    "razorpay": {"name": "Razorpay", "chat": False, "image_generation": False,
                 "requires_key": "", "cost": "payments only"},
    "mock": {"name": "Mock", "chat": False, "image_generation": False,
             "requires_key": "", "cost": "offline test"},
}


def image_providers():
    """Providers with a real image adapter and their key availability."""
    result = []
    for provider, info in CAPABILITIES.items():
        if not info.get("image_generation"):
            continue
        key_name = info.get("requires_key", "")
        result.append({
            "id": provider,
            "name": info["name"],
            "model": os.getenv(info.get("model_env", ""), "gpt-image-1") or "gpt-image-1",
            "sizes": list(info["sizes"]),
            "cost": info["cost"],
            "key_configured": bool(os.getenv(key_name, "").strip()) if key_name else True,
            "limitations": info["limitations"],
        })
    return result


def all_capabilities():
    return {
        "image_generation": image_providers(),
        "text_chat": sorted(
            name for name, info in CAPABILITIES.items() if info.get("chat")
        ),
    }
