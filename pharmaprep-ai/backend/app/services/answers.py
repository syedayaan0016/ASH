"""Replaceable AI provider adapters.

The offline adapter produces a clearly-labelled on-device outline — it never claims
to be AI-generated fact and marks every draft as requiring verification.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


class AnswerProvider:
    name = "base"

    def generate(self, question: dict, subject: str) -> tuple[str, bool]:
        raise NotImplementedError


class OfflineProvider(AnswerProvider):
    """Deterministic on-device outline. No network calls, no fabricated facts."""

    name = "offline"

    def generate(self, question: dict, subject: str) -> tuple[str, bool]:
        marks = question.get("marks") or 5
        qtype = question.get("qtype", "short")
        text = question["text"].strip()
        lead = "On-device draft outline — verify every point against your course material.\n\n"
        if qtype == "mcq":
            body = (
                "Correct option: [check against your question paper or textbook]\n"
                "Reason: [write the pharmacological/pharmaceutical principle here]\n"
                "Why the other options are incorrect: [add concise notes]"
            )
        elif qtype == "fill_blank":
            body = (
                "Answer: [fill from your lecture notes]\n"
                "Context: [add one sentence explaining the completed statement]"
            )
        elif qtype == "difference":
            body = (
                "Introduction: [one-line context]\n"
                "| Aspect | First item | Second item |\n"
                "| --- | --- | --- |\n"
                "| Definition | [add] | [add] |\n"
                "| Mechanism | [add] | [add] |\n"
                "| Clinical/pharmaceutical relevance | [add] | [add] |\n"
                "Key takeaway: [add]"
            )
        elif marks <= 2.5:
            body = (
                "Definition: [add from your notes]\n"
                "Essential points:\n  1. [add]\n  2. [add]\n"
                "Example: [add a relevant example]"
            )
        elif marks <= 5:
            body = (
                "Introduction: [one sentence of context]\n"
                "Definition: [add from your notes]\n"
                "Key points:\n  1. [add]\n  2. [add]\n  3. [add]\n"
                "Example / diagram: [add if relevant]\n"
                "Conclusion: [one sentence]"
            )
        else:
            body = (
                "Introduction: [context and scope]\n"
                "Principle / mechanism: [explain the underlying science]\n"
                "Detailed explanation:\n  1. [add]\n  2. [add]\n  3. [add]\n"
                "Reactions / equations / procedure: [add where applicable]\n"
                "Examples / diagrams: [add where applicable]\n"
                "Conclusion: [link back to the question]"
            )
        return lead + f"Question: {text[:180]}\nSubject: {subject}\n\n" + body, True


class OpenAICompatibleProvider(AnswerProvider):
    """Works with any OpenAI-compatible endpoint; key stays server-side."""

    name = "openai_compatible"

    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    def generate(self, question: dict, subject: str) -> tuple[str, bool]:
        system = (
            "You are a pharmacy exam answer assistant. Answer ONLY from established "
            "pharmaceutical science. Never invent references, citations, marks or facts. "
            "If the question is unreadable or ambiguous, say so instead of guessing. "
            "End with a line 'CONFIDENCE: HIGH' or 'CONFIDENCE: LOW'."
        )
        user = (
            f"Subject: {subject}\nQuestion: {question['text']}\n"
            f"Type: {question['qtype']}\nMarks: {question['marks']}\n"
            "Structure the answer for the given marks."
        )
        payload = json.dumps({
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
        }).encode()
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=payload,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=45) as response:
            data = json.loads(response.read().decode())
        text = data["choices"][0]["message"]["content"].strip()
        uncertain = "CONFIDENCE: LOW" in text.upper() or "CONFIDENCE: HIGH" not in text.upper()
        text = "\n".join(
            line for line in text.splitlines() if "CONFIDENCE:" not in line.upper()
        ).strip()
        if uncertain:
            text += "\n\n[Provider flagged low confidence — verify before use.]"
        return text, uncertain


def get_provider(config: dict) -> tuple[AnswerProvider, str]:
    requested = config.get("ai_provider", "offline")
    if requested == "openai_compatible":
        key = os.environ.get("OPENAI_API_KEY", "")
        if key:
            return (
                OpenAICompatibleProvider(
                    os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
                    key,
                    os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
                ),
                "",
            )
        return OfflineProvider(), (
            "AI provider is configured as openai_compatible but no server-side key is set; "
            "on-device outlines were generated instead."
        )
    return OfflineProvider(), ""
