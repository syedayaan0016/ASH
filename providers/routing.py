"""Pure task-aware routing scorer for ASH.

Design source: ``docs/AI_INFRASTRUCTURE_AUDIT.md`` §6 ("Routing design").

This module is intentionally I/O-free: it scores already-eligible candidate
providers against a task and returns a ``RouteDecision``. Wiring the scorer
into ``LLMRouter`` is a separate, SAGE-gated step (audit §14: submit the
scorer to SAGE before wiring it into ``LLMRouter``).

Scoring formula (audit §6)::

    score = capability_match * 4
          + free_tier * 2
          + health * 2
          + quota_headroom * 2
          - latency_penalty

where ``latency_penalty`` is ``min(1.0, max(0.0, latency_seconds))``.
Paid providers are never selectable: the decision's ``paid_fallback`` is
always ``"disabled"``. The decision never contains provider keys or prompt
text.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

# Task category -> required capability keys (audit §6).
# Categories whose extra capability (long context, vision, audio, tools) is
# not declared by any provider today have no satisfiable candidates.
CATEGORY_REQUIREMENTS = {
    "conversation": ("chat",),
    "reasoning": ("chat", "long_context"),
    "coding": ("chat",),
    "research": ("chat",),
    "summarization": ("chat", "long_context"),
    "planning": ("chat",),
    "image_understanding": ("vision",),
    "audio": ("audio",),
    "tool_execution": ("tools",),
    "offline": ("local",),
}


def task_requirements(task):
    """Return the required capability keys for a task mapping.

    ``task`` must be a mapping with a known ``category``; an explicit
    ``required_capabilities`` entry overrides the category mapping.
    Raises ``TypeError`` for a non-mapping task and ``ValueError`` for an
    unknown category.
    """
    if not isinstance(task, Mapping):
        raise TypeError("task must be a mapping")
    category = task.get("category")
    if not isinstance(category, str) or category not in CATEGORY_REQUIREMENTS:
        raise ValueError(f"unknown task category: {category!r}")
    required = task.get("required_capabilities")
    if required is None:
        required = CATEGORY_REQUIREMENTS[category]
    if isinstance(required, str):
        required = (required,)
    return tuple(required)


@dataclass(frozen=True)
class ProviderFact:
    """Static facts about one candidate provider (no I/O)."""

    capabilities: dict
    free_tier: bool | None
    health: str
    latency_seconds: float = 0.0
    quota_headroom: bool = True


@dataclass
class RouteDecision:
    """Routing outcome (audit §6: selected, reasons, fallbacks, paid_fallback)."""

    selected: str | None
    reasons: list
    fallbacks: list
    paid_fallback: str = "disabled"


def score_provider(required_capabilities, fact):
    """Score one candidate provider.

    Implements the audit §6 formula::

        score = capability_match * 4
              + free_tier * 2
              + health * 2
              + quota_headroom * 2
              - latency_penalty

    Returns ``(score, matched, total)``.
    """
    required = tuple(required_capabilities)
    total = len(required)
    matched = sum(1 for cap in required if fact.capabilities.get(cap))
    capability_match = matched / total if total else 1.0
    score = capability_match * 4.0
    if fact.free_tier:
        score += 2.0
    if fact.health == "healthy":
        score += 2.0
    if fact.quota_headroom:
        score += 2.0
    penalty = min(1.0, max(0.0, fact.latency_seconds))
    score -= penalty
    return score, matched, total


def route(task, candidates, facts):
    """Score eligible candidate providers and pick the best one.

    ``task`` is a mapping (see ``task_requirements``).
    ``candidates`` is an iterable of provider ids; ordering breaks ties.
    ``facts`` maps provider id -> :class:`ProviderFact`.

    Paid providers (``free_tier is False``) are never selectable: the
    decision's ``paid_fallback`` is always ``"disabled"``.
    """
    required = task_requirements(task)
    ordered = list(candidates)
    reasons = []
    scored = []
    for name in ordered:
        fact = facts.get(name)
        if fact is None:
            reasons.append(f"{name}: missing ProviderFact")
            continue
        if fact.free_tier is False:
            reasons.append(
                f"{name}: not selectable (paid fallback is disabled)"
            )
            continue
        score, matched, total = score_provider(required, fact)
        scored.append((score, name))
        reasons.append(
            f"{name}: score {score:.2f} "
            f"(capability match {matched}/{total})"
        )

    selected = None
    best_score = None
    for score, name in scored:
        # Highest score wins; ties keep the earliest candidate in order.
        if best_score is None or score > best_score:
            best_score = score
            selected = name

    if not reasons:
        reasons.append("no candidates")

    fallbacks = [name for name in ordered if name != selected]
    return RouteDecision(selected=selected, reasons=reasons,
                         fallbacks=fallbacks,
                         paid_fallback="disabled")
