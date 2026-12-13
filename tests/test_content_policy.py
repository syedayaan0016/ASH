"""Conversation policy is style-independent and auditable."""
from core import content_policy
from core.assistant import LAST_CONTEXT, SYSTEM


def test_policy_does_not_moralize_profanity():
    text = content_policy.policy_instruction()
    assert "do not moralize" in text.lower()
    assert "profanity" in text.lower() and "not inherently harmful" in text.lower()
    assert "explain" in text.lower() and "refused" in text.lower() or "declined" in text.lower()


def test_policy_never_claims_provider_bypass():
    text = content_policy.policy_instruction()
    assert "never pretend" in text.lower()
    assert "never bypass" in text.lower()


def test_policy_flags_are_non_sensitive():
    flags = content_policy.policy_flags("Explain the risks of X", "It is safe if Y")
    assert set(flags) == {"educational_context", "profanity_detected", "policy_version"}
    assert "Explain" not in str(flags)
    assert flags["educational_context"] is True
    assert flags["profanity_detected"] is False
    assert content_policy.policy_flags("shit", "")["profanity_detected"] is True
    assert content_policy.policy_flags("hello there", "")["profanity_detected"] is False
    assert content_policy.policy_flags("shell", "")["profanity_detected"] is False
    assert content_policy.policy_flags("Michelle", "")["profanity_detected"] is False
    assert content_policy.policy_flags("show me", "")["profanity_detected"] is False
    assert content_policy.policy_flags("what the hell", "")["profanity_detected"] is True
    assert content_policy.policy_flags("show me", "")["educational_context"] is False


def test_system_prompt_includes_policy_and_personality():
    assert "CONVERSATION POLICY" in SYSTEM
    assert "ACTIVE PERSONALITY" in SYSTEM
