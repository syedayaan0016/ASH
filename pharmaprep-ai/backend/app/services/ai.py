"""Provider-independent answer drafting. Outputs are reviewable skeletons, never fabricated facts."""
from typing import Protocol

import httpx

from app.config import settings


class AIProvider(Protocol):
    name: str

    def generate(self, question: dict) -> tuple[str, bool]:
        """Return (draft_text, uncertain)."""


class LocalTemplateProvider:
    """On-device, deterministic structured outline tied strictly to the supplied question text."""

    name = "local-template"

    def generate(self, question: dict) -> tuple[str, bool]:
        text = question["text"].strip()
        marks = question.get("marks")
        q_type = question.get("q_type", "short")
        if q_type == "mcq":
            draft = (
                f"**Question:** {text}\n\n"
                "**Correct option:** _(select the option)_\n\n"
                "**Reason:** _(write why this option is correct)_\n\n"
                "**Why the other options are incorrect:** _(briefly note each)_\n"
            )
        elif q_type in {"fill", "fill_blank"}:
            draft = f"**Question:** {text}\n\n**Answer:** _(fill the blank)_\n\n**Context:** _(one supporting line)_\n"
        elif q_type == "difference":
            draft = (
                f"**Question:** {text}\n\n"
                "| Basis | First item | Second item |\n|---|---|---|\n"
                "| Definition | _(add)_ | _(add)_ |\n"
                "| Mechanism | _(add)_ | _(add)_ |\n"
                "| Example | _(add)_ | _(add)_ |\n"
            )
        elif marks is not None and marks >= 10 or q_type == "long":
            draft = (
                f"**Question:** {text}\n\n"
                "**1. Introduction** — _(set the context)_\n\n"
                "**2. Relevant principles / mechanism** — _(explain step by step)_\n\n"
                "**3. Equations or reactions (if applicable)** — _(add from your course material)_\n\n"
                "**4. Worked example / diagram** — _(add from your course material)_\n\n"
                "**5. Conclusion** — _(one-line summary)_\n"
            )
        elif marks is not None and marks >= 5 or q_type == "definition":
            draft = (
                f"**Question:** {text}\n\n"
                "**Introduction** — _(one line)_\n\n"
                "**Definition** — _(define the key term)_\n\n"
                "**Key points**\n1. _(point)_\n2. _(point)_\n3. _(point)_\n\n"
                "**Example** — _(add one)_\n\n"
                "**Conclusion** — _(one line, if relevant)_\n"
            )
        else:
            draft = (
                f"**Question:** {text}\n\n"
                "**Definition** — _(one or two lines)_\n\n"
                "**Essential points**\n- _(point)_\n- _(point)_\n\n"
                "**Example** — _(add one)_\n"
            )
        return draft, True


class HttpProvider:
    """External provider adapter. Used only when an endpoint and key are configured by the owner."""

    name = "http"

    def __init__(self, endpoint: str, api_key: str, model: str = ""):
        self.endpoint = endpoint
        self.api_key = api_key
        self.model = model

    def generate(self, question: dict) -> tuple[str, bool]:
        payload = {
            "question": question["text"],
            "marks": question.get("marks"),
            "type": question.get("q_type"),
            "model": self.model,
        }
        response = httpx.post(
            self.endpoint,
            json=payload,
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=30.0,
        )
        response.raise_for_status()
        data = response.json()
        text = str(data.get("text", "")).strip()
        if not text:
            raise RuntimeError("The AI provider returned an empty answer")
        return text, bool(data.get("uncertain", True))


def get_provider(provider_override: str | None = None) -> AIProvider:
    provider = provider_override or settings.ai_provider
    if provider in {"http", "openai_compatible"} and settings.ai_endpoint and settings.ai_api_key:
        return HttpProvider(settings.ai_endpoint, settings.ai_api_key, settings.ai_model)
    return LocalTemplateProvider()
