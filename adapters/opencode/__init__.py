"""OpenCode adapter for the shared specialist registry.

Renders canonical specialist definitions into OpenCode-native agent/skill
configuration. Read-only rendering: it never modifies
``~/.config/opencode`` and never installs anything. Callers decide where (if
anywhere) to write rendered output, which is a gated configuration change.
"""
from __future__ import annotations

from pathlib import Path

from shared.agents import SharedRegistry

OUTPUT_DIR = Path(__file__).resolve().parent / "output"


def _frontmatter(fields: dict) -> str:
    lines = ["---"]
    for key, value in fields.items():
        if isinstance(value, list):
            lines.append(f"{key}:")
            for item in value:
                lines.append(f"  - {item}")
        elif isinstance(value, dict):
            lines.append(f"{key}:")
            for k, v in value.items():
                lines.append(f"  {k}: {v}")
        else:
            lines.append(f"{key}: {value}")
    lines.append("---")
    return "\n".join(lines)


def render_agent(spec) -> str:
    """Render one specialist as an OpenCode agent Markdown file."""
    permission = {
        "edit": "deny" if spec.is_gate else "allow",
        "bash": "deny" if spec.is_gate else {"*": "allow", "rm -rf /*": "deny", "rm -rf ~*": "deny"},
        "task": {"*": "allow"},
    }
    fields = {
        "description": spec.description,
        "mode": "primary" if spec.is_gate else "subordinate",
        "temperature": 0.2 if spec.is_gate else 0.4,
        "permission": permission,
    }
    blocks = [
        _frontmatter(fields),
        "",
        f"# {spec.name} — {spec.specialization}",
        "",
        spec.description,
        "",
        "## Harnesses",
        ", ".join(spec.harnesses),
        "",
        "## Capabilities",
        ", ".join(spec.capabilities),
        "",
        "## Tools allowed",
        ", ".join(spec.tools) or "(none)",
        "",
        "## Context scope",
        ", ".join(spec.context_scope) or "(none)",
        "",
        "## Gate role",
        "yes" if spec.is_gate else "no",
        "",
        "## Canonical source",
        spec.source_ref,
        "",
    ]
    return "\n".join(blocks)


def render_all(registry: SharedRegistry | None = None) -> dict:
    """Render every non-gate specialist as an OpenCode agent file content.

    Gate roles (TITAN, SAGE) are rendered as governance docs, not executable
    agents, because OpenCode agents should not self-approve.
    """
    registry = registry or SharedRegistry.load()
    out = {}
    for spec in registry:
        if spec.is_gate:
            continue
        out[f"{spec.id}.md"] = render_agent(spec)
    return out


def write_samples(registry: SharedRegistry | None = None) -> dict:
    """Write rendered OpenCode agent samples to adapters/opencode/output/.

    Non-gated: writes only into the repo, never to ~/.config/opencode.
    Returns the list of written paths.
    """
    registry = registry or SharedRegistry.load()
    rendered = render_all(registry)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    for name, content in rendered.items():
        path = OUTPUT_DIR / name
        path.write_text(content, encoding="utf-8")
        written.append(str(path))
    return written

__all__ = ["OUTPUT_DIR", "render_agent", "render_all", "write_samples"]
