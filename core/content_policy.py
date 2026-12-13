"""Auditable conversation policy, independent of personality settings.

This is a prompt-level policy contract. It does not bypass provider safety
filters and does not replace filesystem/proposal safety in
``automation/safety.py``.
"""
from __future__ import annotations

POLICY_INSTRUCTION = """CONVERSATION POLICY (auditable, style-independent):

- Treat sensitive but appropriate discussions (health, relationships,
  identity, grief, belief, sexuality, legal or financial context) as valid
  topics. Respond respectfully and factually; do not moralize unnecessarily.
- Distinguish educational, creative or factual questions from requests for
  real-world harm. Context matters: a question about a term, a risk, a work
  of fiction or a safety topic is not inherently an inappropriate request.
- Ordinary profanity, swearing in quoted material, and creative character
  voice are not inherently harmful. Never treat a swear word alone as a
  reason to refuse or lecture.
- If a request must be declined, say so plainly, give the concrete reason,
  and offer a safe alternative when one exists. Never lecture or moralize.
- Never pretend a provider supports a capability it does not. Never bypass
  or silently work around provider restrictions; if a provider refuses,
  report that honestly.
- Keep safety decisions explainable: the user should be able to see which
  rule caused a refusal.
"""

import re

EDUCATIONAL_HINTS = (
    "what", "why", "how", "explain", "define", "meaning", "difference",
    "history", "safe", "risk", "example", "theory", "fiction", "character",
)


def policy_instruction():
    return POLICY_INSTRUCTION


def policy_flags(question, answer=""):
    """Non-sensitive flags for the local trace/audit surface."""
    text = f"{question} {answer}".lower()
    words = set(re.findall(r"[a-z0-9_]{2,}", text))
    return {
        "educational_context": any(hint in words for hint in EDUCATIONAL_HINTS),
        "profanity_detected": bool(re.search(
            r"\b(?:hell|damn|shit|fuck)\b", text
        )),
        "policy_version": "1.0",
    }
