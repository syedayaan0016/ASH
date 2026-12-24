"""Codex adapter for the shared specialist registry.

Renders canonical specialist definitions into Codex-compatible project
guidance (AGENTS.md fragments). Codex CLI reads AGENTS.md in the project
directory. Read-only rendering: never modifies platform config, never installs.
"""
from __future__ import annotations

from pathlib import Path

from shared.agents import SharedRegistry

OUTPUT_DIR = Path(__file__).resolve().parent / "output"


def _agent_section(spec) -> str:
    lines = [
        f"## {spec.name}",
        "",
        spec.description,
        "",
        "**Specialization:** " + spec.specialization,
        "**Gate role:** " + ("yes — governance only, never implements" if spec.is_gate else "no"),
        "**Tools allowed:** " + (", ".join(spec.tools) or "none"),
        "**Context scope:** " + (", ".join(spec.context_scope) or "none"),
        "**Canonical source:** " + spec.source_ref,
        "",
    ]
    if spec.capabilities:
        lines += ["**Capabilities:**", ", ".join(spec.capabilities), ""]
    return "\n".join(lines)


def render_agents_agentes_md(registry: SharedRegistry | None = None) -> str:
    """Render all specialists as one AGENTS.md-compatible document."""
    registry = registry or SharedRegistry.load()
    lines = [
        "# ASH Specialist Agents",
        "",
        (
            "Canonical specialist definitions live once in `shared/agents/` (or the "
            "ASH workforce registry) and are rendered here for Codex. Each agent is "
            "load-on-demand and respects least-privilege permissions."
        ),
        "",
        "## Gate roles (governance — never implement, never bypass)",
        "",
    ]
    for spec in registry.gate_roles():
        lines.append(f"- **{spec.name}**: {spec.description}")
    lines += [
        "",
        "## Specialist agents",
        "",
    ]
    for spec in registry.non_gate_roles():
        lines.append(_agent_section(spec))
    lines += [
        "## Delegation",
        "",
        (
            "TITAN orchestrates and delegates to non-gate specialists by capability "
            "overlap. SAGE reviews and approves gated actions; TITAN must not bypass "
            "SAGE."
        ),
        "",
    ]
    return "\n".join(lines)


def write_samples(registry: SharedRegistry | None = None) -> str:
    registry = registry or SharedRegistry.load()
    content = render_agents_agentes_md(registry)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / "AGENTS.md"
    path.write_text(content, encoding="utf-8")
    return str(path)

__all__ = ["OUTPUT_DIR", "render_agents_agentes_md", "write_samples"]
