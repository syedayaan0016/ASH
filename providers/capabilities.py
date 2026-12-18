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
    "cloudflare": {
        "name": "Cloudflare Workers AI",
        "chat": False,
        "image_generation": True,
        "requires_key": "CLOUDFLARE_API_TOKEN",
        "cost": "free daily quota (10,000 Neurons)",
        "sizes": ("512x512", "768x768", "1024x1024"),
        "model_env": "",
        "limitations": (
            "FLUX.1-schnell on Cloudflare's free daily Neuron allowance; "
            "prompts are sent to Cloudflare. Requires Account ID + API token "
            "(CLOUDFLARE_API_TOKEN or CLOUDFLARE_WORKERS_AI_API_KEY)."
        ),
    },
    "pollinations": {
        "name": "Pollinations classic",
        "chat": False,
        "image_generation": True,
        "requires_key": "",
        "cost": "free best-effort",
        "sizes": ("512x512", "768x768"),
        "model_env": "",
        "limitations": (
            "Legacy no-key GET endpoint; one request per 45 seconds, "
            "watermarked JPEG, no uptime guarantee. Do not rely on it."
        ),
    },
    "groq": {"name": "Groq", "chat": True, "image_generation": False,
             "requires_key": "GROQ_API_KEY", "cost": "free tier"},
    "cloudflare-workers-ai": {
        "name": "Cloudflare Workers AI",
        "chat": True,
        "image_generation": False,
        "requires_key": "CLOUDFLARE_WORKERS_AI_API_KEY",
        "cost": "free daily Neuron allowance",
        "limitations": "Requires Account ID + API token; prompts go to Cloudflare.",
    },
    "sambanova": {"name": "SambaNova Cloud", "chat": True,
                  "image_generation": False,
                  "requires_key": "SAMBA_NOVA_API_KEY",
                  "cost": "free tier (rate limited)"},
    "llama-cpp": {"name": "llama.cpp (local)", "chat": True,
                  "image_generation": False, "requires_key": "",
                  "cost": "local"},
    "gemini": {
        "name": "Gemini image",
        "chat": True,
        "image_generation": True,
        "requires_key": "GEMINI_API_KEY",
        "cost": "free tier (quota)",
        "sizes": ("1024x1024", "1024x1536", "1536x1024"),
        "model_env": "GEMINI_IMAGE_MODEL",
        "limitations": (
            "Free-tier image generation with quota limits; prompts are sent "
            "to Google. Uses GEMINI_API_KEY already configured for chat."
        ),
    },
    "anthropic": {"name": "Anthropic", "chat": True, "image_generation": False,
                  "requires_key": "ANTHROPIC_API_KEY", "cost": "paid"},
    "openrouter": {"name": "OpenRouter", "chat": True, "image_generation": False,
                   "requires_key": "OPENROUTER_API_KEY", "cost": "varies"},
    "deepseek": {"name": "DeepSeek", "chat": True, "image_generation": False,
                 "requires_key": "DEEPSEEK_API_KEY", "cost": "paid (free tier unverified)"},
    "perplexity": {"name": "Perplexity", "chat": True, "image_generation": False,
                   "requires_key": "PERPLEXITY_API_KEY", "cost": "paid"},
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
            "model": os.getenv(info.get("model_env", ""), "gpt-image-1") or "gpt-image-1"
            if info.get("model_env") else "flux-1-schnell",
            "sizes": list(info["sizes"]),
            "cost": info["cost"],
            "key_configured": bool(os.getenv(key_name, "").strip()) if key_name else True,
            "account_configured": bool(os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip())
            if provider == "cloudflare" else True,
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
