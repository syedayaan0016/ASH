"""Structured context compaction for long conversations.

The assistant keeps only a bounded tail of messages on disk, but a single
exchange can still be very large. This module turns older exchanges into a
short, deterministic summary (no model call, fully offline) and keeps the
most recent exchanges verbatim, so the prompt stays within a token budget
without losing user instructions or splitting a user turn from its reply.
"""

import os
import re

from core.relevance import build_exchanges

DEFAULT_MAX_TOKENS = 2000
MIN_SUMMARY_CHARS = 200
MAX_SUMMARY_CHARS = 4000

_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")


def estimate_tokens(text):
    """Rough token estimate: ~4 characters per token."""
    if not isinstance(text, str):
        return 0
    return max(0, len(text) // 4)


def messages_tokens(messages):
    return sum(estimate_tokens(m.get("content", "")) for m in messages)


def context_budget(default=DEFAULT_MAX_TOKENS):
    """Parse ASH_CONTEXT_BUDGET safely; junk values fall back to the default."""
    raw = os.getenv("ASH_CONTEXT_BUDGET")
    if raw is None or not str(raw).strip():
        return default
    try:
        return max(200, int(str(raw).strip()))
    except (TypeError, ValueError):
        return default


def _first_sentence(text, limit=160):
    clean = " ".join(str(text).split())
    if not clean:
        return ""
    sentence = _SENTENCE_BREAK.split(clean, 1)[0]
    if len(sentence) > limit:
        sentence = sentence[:limit].rsplit(" ", 1)[0] + "..."
    return sentence


def summarize_exchanges(exchanges, max_chars=MAX_SUMMARY_CHARS):
    """Deterministic extractive summary of dropped exchanges."""
    lines = []
    for exchange in exchanges:
        user = next(
            (m["content"] for m in exchange if m.get("role") == "user"),
            "",
        )
        assistant = next(
            (m["content"] for m in exchange if m.get("role") == "assistant"),
            "",
        )
        question = _first_sentence(user)
        if not question:
            continue
        line = f"- User asked: {question}"
        reply = _first_sentence(assistant, limit=120)
        if reply:
            line += f" | Reply began: {reply}"
        lines.append(line)

    if not lines:
        return ""

    summary = "\n".join(lines)
    budget = max(MIN_SUMMARY_CHARS, int(max_chars))
    if len(summary) > budget:
        summary = summary[:budget].rsplit("\n", 1)[0] + "\n- ..."
    return summary


def compact_history(messages, max_tokens=None, keep_recent=2):
    """Compact a message list toward a token budget.

    Contract: the newest exchange is always kept whole in order, so a single
    oversized exchange can still exceed the budget (never split a user turn
    from its reply). Older exchanges are summarized, and extra kept
    exchanges are folded into that summary when the budget would otherwise
    be exceeded. Returns a dict with the kept messages, an optional summary
    of dropped older exchanges, and counts for the UI trace.
    """
    if max_tokens is None:
        max_tokens = context_budget()
    try:
        max_tokens = max(200, int(max_tokens))
    except (TypeError, ValueError):
        max_tokens = DEFAULT_MAX_TOKENS

    clean = [
        m for m in (messages or [])
        if isinstance(m, dict)
        and m.get("role") in ("user", "assistant")
        and isinstance(m.get("content"), str)
        and m["content"].strip()
    ]
    before = messages_tokens(clean)
    result = {
        "messages": clean,
        "summary": "",
        "dropped_exchanges": 0,
        "estimated_tokens_before": before,
        "estimated_tokens_after": before,
    }
    if before <= max_tokens:
        return result

    exchanges = build_exchanges(clean)
    keep = max(1, min(int(keep_recent), len(exchanges)))
    recent = exchanges[-keep:]
    older = exchanges[:-keep]

    # Drop oldest exchanges until the kept tail fits the budget.
    kept = list(recent)
    while older:
        candidate = older[-1:] + kept
        candidate_messages = [m for ex in candidate for m in ex]
        if messages_tokens(candidate_messages) <= max_tokens:
            kept = candidate
            older = older[:-1]
        else:
            break

    # If the kept tail alone is still too large, fold its oldest exchanges
    # into the summary (never below the newest exchange).
    while len(kept) > 1 and messages_tokens([m for ex in kept for m in ex]) > max_tokens:
        older.append(kept.pop(0))

    dropped = older

    kept_messages = [m.copy() for ex in kept for m in ex]
    summary = summarize_exchanges(dropped) if dropped else ""

    # The summary shares the budget: shrink it if the prompt would overflow.
    while summary and messages_tokens(kept_messages) + estimate_tokens(summary) > max_tokens:
        if len(summary) <= MIN_SUMMARY_CHARS:
            summary = ""
            break
        summary = summary[: int(len(summary) * 0.7)].rsplit("\n", 1)[0]

    result.update({
        "messages": kept_messages,
        "summary": summary,
        "dropped_exchanges": len(dropped),
        "estimated_tokens_after": (
            messages_tokens(kept_messages) + estimate_tokens(summary)
        ),
    })
    return result
