"""User-controlled personality settings, separate from safety policy.

Settings are stored in ``config/personality.json`` (gitignored). They change
only style and tone; they never alter safety rules or provider restrictions.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from core.context import MtimeFileCache

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FILE = PROJECT_ROOT / "config" / "personality.json"
_PERSONALITY_CACHE = MtimeFileCache(max_entries=16)

MODES = ("casual", "professional", "direct", "custom")
DEFAULTS = {
    "mode": "casual",
    "tone": "warm, intelligent and supportive",
    "profanity_permitted": False,
    "custom_instructions": "",
}

MODE_INSTRUCTIONS = {
    "casual": (
        "Use natural conversational language. Be relaxed and friendly. "
        "Light humour and occasional emojis are acceptable when they help."
    ),
    "professional": (
        "Use precise, respectful, business-appropriate language. Structure "
        "longer answers clearly and avoid emojis unless the user asks."
    ),
    "direct": (
        "Be concise and matter-of-fact. Lead with the answer, then evidence "
        "or next steps. Avoid small talk, hedging and filler."
    ),
    "custom": "Follow the user's custom style instructions below.",
}


def personality_path(path=None):
    if path is not None:
        return Path(path)
    override = os.getenv("ASH_PERSONALITY_FILE")
    return Path(override) if override else DEFAULT_FILE


def validate(data):
    """Coerce a settings dict into a safe, complete profile."""
    if not isinstance(data, dict):
        raise ValueError("Personality settings must be an object.")
    mode = str(data.get("mode", DEFAULTS["mode"])).strip().lower()
    if mode not in MODES:
        raise ValueError(f"Unknown personality mode: {mode}")
    tone = str(data.get("tone", DEFAULTS["tone"])).strip()[:300]
    if not tone:
        tone = DEFAULTS["tone"]
    profanity = data.get("profanity_permitted", False)
    if not isinstance(profanity, bool):
        raise ValueError("profanity_permitted must be a boolean.")
    custom = str(data.get("custom_instructions", "") or "").strip()[:1000]
    return {
        "mode": mode,
        "tone": tone,
        "profanity_permitted": profanity,
        "custom_instructions": custom,
    }


def load_personality(path=None):
    target = personality_path(path)

    def _read():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return dict(DEFAULTS)
        try:
            return validate(raw)
        except ValueError:
            return dict(DEFAULTS)

    return dict(_PERSONALITY_CACHE.get_or_load(target, _read))


def save_personality(data, path=None):
    profile = validate(data)
    target = personality_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    os.replace(temporary, target)
    _PERSONALITY_CACHE.invalidate(target)
    return profile


def public_profile(path=None):
    """Settings safe for the local API/UI (no secrets are present anyway)."""
    return load_personality(path)


def personality_instruction(profile=None, fallback_personality=""):
    """Build the system-prompt block for the active personality."""
    profile = validate(profile or load_personality())
    parts = [
        "ACTIVE PERSONALITY (style only; it does not change safety policy):",
        f"Mode: {profile['mode']}.",
        f"Tone: {profile['tone']}.",
        MODE_INSTRUCTIONS[profile["mode"]],
    ]
    if profile["mode"] == "custom" and profile["custom_instructions"]:
        parts.append("User style instructions: " + profile["custom_instructions"])
    if profile["profanity_permitted"]:
        parts.append(
            "Profanity is permitted as a conversational style when it fits the "
            "user's tone. It is never a reason to weaken safety or provider rules."
        )
    else:
        parts.append("Keep language clean and professional unless the user asks otherwise.")
    if fallback_personality and profile["mode"] == "casual":
        parts.append("Baseline personality from identity: " + str(fallback_personality)[:300])
    return "\n".join(parts)
