"""Claude Code adapter for the shared specialist registry.

Renders canonical specialist definitions into Claude Code-compatible project
guidance (CLAUDE.md). Claude Code reads CLAUDE.md in the project directory.
Read-only rendering: never modifies platform config, never installs.
"""
from __future__ import annotations

from pathlib import Path

from shared.agents import SharedRegistry

OUTPUT_DIR = Path(__file__).resolve().parent / "output"


def render_claude_md(registry: SharedRegistry | None = None) -> str:
    registry = registry or SharedRegistry.load()
    lines = [
        "# ASH Specialist Agents (Claude Code)",
        "",
        (
            "Canonical specialist definitions live once in `shared/agents/` (or the "
            "ASH workforce registry) and are rendered here for Claude Code. Agents "
            "are load-on-demand and respect least-privilege permissions."
        ),
        "",
        "## Gate roles (governance — never implement, never bypass SAGE)",
        "",
    ]
    for spec in registry.gate_roles():
        lines += [
            f"### {spec.name}",
            spec.description,
            "",
        ]
    lines += ["## Specialist agents", ""]
    for spec in registry.non_gate_roles():
        lines += [
            f"### {spec.name}",
            spec.description,
            "",
            "- Specialization: " + spec.specialization,
            "- Capabilities: " + (", ".join(spec.capabilities) or "none"),
            "- Tools: " + (", ".join(spec.tools) or "none"),
            "- Canonical source: " + spec.source_ref,
            "",
        ]
    lines += [
        "## Delegation and gate",
        "",
        (
            "TITAN orchestrates and delegates to non-gate specialists. SAGE reviews "
            "and approves gated actions; TITAN must not bypass SAGE. Never disable "
            "failing tests to achieve a passing result."
        ),
        "",
    ]
    return "\n".join(lines)


def write_samples(registry: SharedRegistry | None = None) -> str:
    registry = registry or SharedRegistry.load()
    content = render_claude_md(registry)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / "CLAUDE.md"
    path.write_text(content, encoding="utf-8")
    return str(path)

__all__ = ["OUTPUT_DIR", "render_claude_md", "write_samples"]
