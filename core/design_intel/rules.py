"""Design-review rule catalogue.

Every rule is a deterministic textual check with a named source so a finding
can be traced back to the guidance it came from. The sources were reviewed as
shallow clones on 2026-12-22 (see docs/DESIGN_INTELLIGENCE.md); only their
published guidance is re-expressed here, no external code is copied or run.
"""
from __future__ import annotations

from dataclasses import dataclass

HALLMARK = "Hallmark (Nutlope/hallmark, MIT)"
IMPECCABLE = "Impeccable (pbakaus/impeccable, Apache-2.0)"
UNSLOP = "Unslop (nattergabriel/unslop, MIT)"
ASH = "ASH Liquid Glass design system (docs/DESIGN.md)"


@dataclass(frozen=True)
class Rule:
    id: str
    severity: str          # "error" | "warning" | "info"
    title: str
    guidance: str
    source: str

    def to_dict(self):
        return {
            "id": self.id, "severity": self.severity, "title": self.title,
            "guidance": self.guidance, "source": self.source,
        }


_RULES = [
    Rule("transition-all", "warning", "transition: all",
         "List the properties you animate; 'all' animates layout and paint by accident.",
         HALLMARK),
    Rule("layout-animation", "warning", "Animating layout properties",
         "Animate transform, opacity or grid-template-rows instead of width, height, "
         "top, left, margin or padding: layout properties force a reflow every frame.",
         UNSLOP),
    Rule("reduced-motion-missing", "warning", "No prefers-reduced-motion fallback",
         "Every transition or animation needs a prefers-reduced-motion: reduce fallback.",
         HALLMARK),
    Rule("overflow-x-hidden", "warning", "overflow-x: hidden",
         "Use overflow-x: clip on html and body; hidden creates a scroll container "
         "and can break sticky/fixed descendants. Never use 100vw for width.",
         HALLMARK),
    Rule("viewport-width", "warning", "100vw sizing",
         "100vw includes the scrollbar and overflows; size with 100% or a capped container.",
         HALLMARK),
    Rule("reflexive-gradient", "warning", "Reflexive purple-to-blue gradient",
         "A purple-to-blue/cyan gradient is the default AI-generated look. Earn the "
         "gradient from the brand or drop it.",
         UNSLOP),
    Rule("emoji-icon", "warning", "Emoji used as an icon",
         "Use a real icon component instead of an emoji for navigation, markers or bullets.",
         UNSLOP),
    Rule("img-missing-alt", "error", "<img> without alt",
         "Give every image an alt text, or alt=\"\" when it is purely decorative.",
         IMPECCABLE),
    Rule("input-missing-label", "error", "Form control without an accessible name",
         "Add a <label for>, aria-label or aria-labelledby to every form control.",
         IMPECCABLE),
    Rule("click-without-role", "error", "Click handler on a non-interactive element",
         "Use <button>/<a>, or add role and tabindex plus keyboard handling.",
         IMPECCABLE),
    Rule("html-missing-lang", "error", "<html> without lang",
         "Set lang on the root element so screen readers and hyphenation work.",
         IMPECCABLE),
    Rule("heading-skip", "warning", "Skipped heading level",
         "Keep heading levels sequential (h1, h2, h3) whatever the visual size.",
         UNSLOP),
    Rule("card-in-card", "warning", "Card nested inside a card",
         "Collapse the inner card into spacing and type instead of stacking borders.",
         HALLMARK),
    Rule("placeholder-asset", "warning", "Placeholder image source",
         "Supply the real asset or remove the element; do not ship a placeholder.",
         UNSLOP),
    Rule("focus-visible-missing", "warning", "No :focus-visible style",
         "Interactive elements need a visible, instant :focus-visible state.",
         HALLMARK),
    Rule("body-type-small", "warning", "Body text below 16px",
         "Body copy should be 16px or larger with at least 1.3 line-height.",
         UNSLOP),
    Rule("glass-opaque-background", "warning", "Opaque background under backdrop-filter",
         "Liquid Glass reads through its surface: pair backdrop-filter with a translucent "
         "background (rgba or a gradient with alpha), not an opaque colour.",
         ASH),
]

RULES = {rule.id: rule for rule in _RULES}
SEVERITIES = ("info", "warning", "error")

__all__ = ["ASH", "HALLMARK", "IMPECCABLE", "RULES", "SEVERITIES", "UNSLOP", "Rule"]
