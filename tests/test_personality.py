"""Personality profile tests (style only, never safety)."""
import json

import pytest

from core import personality


@pytest.fixture
def profile_file(tmp_path, monkeypatch):
    path = tmp_path / "personality.json"
    monkeypatch.setenv("ASH_PERSONALITY_FILE", str(path))
    return path


def test_defaults_are_safe(profile_file):
    profile = personality.load_personality()
    assert profile == personality.DEFAULTS
    assert profile["profanity_permitted"] is False


def test_validate_modes_and_bounds(profile_file):
    for mode in personality.MODES:
        assert personality.validate({"mode": mode})["mode"] == mode
    with pytest.raises(ValueError):
        personality.validate({"mode": "evil"})
    with pytest.raises(ValueError):
        personality.validate({"profanity_permitted": "yes"})
    profile = personality.validate({"tone": "x" * 1000, "custom_instructions": "y" * 5000})
    assert len(profile["tone"]) <= 300
    assert len(profile["custom_instructions"]) <= 1000


def test_save_load_round_trip(profile_file):
    saved = personality.save_personality({
        "mode": "direct", "tone": "blunt but kind",
        "profanity_permitted": True, "custom_instructions": "no emojis",
    })
    loaded = personality.load_personality()
    assert loaded == saved
    assert json.loads(profile_file.read_text()) == saved


def test_corrupt_file_falls_back(profile_file):
    profile_file.write_text("{not json", encoding="utf-8")
    assert personality.load_personality() == personality.DEFAULTS


def test_instruction_respects_mode_and_profanity(profile_file):
    direct = personality.personality_instruction({
        "mode": "direct", "tone": "blunt", "profanity_permitted": False,
        "custom_instructions": "",
    })
    assert "Mode: direct" in direct
    assert "Lead with the answer" in direct
    assert "Keep language clean" in direct

    casual = personality.personality_instruction({
        "mode": "casual", "tone": "warm", "profanity_permitted": True,
        "custom_instructions": "",
    }, fallback_personality="original warm style")
    assert "Profanity is permitted as a conversational style" in casual
    assert "does not change safety policy" in casual
    assert "original warm style" in casual


def test_custom_instructions_are_bounded(profile_file):
    custom = personality.personality_instruction({
        "mode": "custom", "tone": "calm", "profanity_permitted": False,
        "custom_instructions": "speak softly",
    })
    assert "speak softly" in custom
