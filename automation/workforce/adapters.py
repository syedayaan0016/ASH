"""Platform adapters: render canonical workforce definitions natively.

Every adapter is a pure renderer plus an explicit export to a caller-chosen
directory. Nothing here writes live platform configuration: installing the
generated files into ``~/.config/opencode`` or ``~/.codex`` is a separate,
reviewed action.

Platform notes (all verified 2026-12-14 on this device, opencode v2.5.1 /
codex-cli 0.171.0, via ``opencode debug agents`` / ``codex debug prompt-input``
against isolated config dirs):

OpenCode
- ``<project>/.opencode/agents/<id>.md`` with YAML frontmatter
  ``description``/``mode: subagent``/``tools:`` + prompt body: VERIFIED.
  All 13 workforce agents appear in ``debug agents`` with system prompt and
  tool deny/allow rules materialised (e.g. ``code-reviewer`` → edit/shell deny).
- ``<project>/.opencode/opencode.json`` ``agents`` object: VERIFIED for
  ``description``/``mode``/``model``/``system`` (``system`` sets the prompt;
  ``prompt`` does NOT). ``tools`` and ``permission`` keys in JSON config are
  silently inert in this build — the fragment therefore omits them rather
  than pretending to enforce. Use the markdown files for tool enforcement.
- ``XDG_CONFIG_HOME`` is NOT honoured by this build (global config always
  reads ``~/.config/opencode``); ``~/.opencode`` is a config source but its
  ``agents/`` subdirectory was not tested. Project ``.opencode/`` is the
  proven surface.

Codex
- ``$CODEX_HOME/agents/<id>.toml`` (typically ``~/.codex/agents/``) with
  ``name``/``description``/``developer_instructions``/
  ``model_reasoning_effort``/``sandbox_mode``: VERIFIED — all 13 roles appear
  as ``spawn_agent`` ``agent_type`` overrides with description and reasoning
  effort applied. ``sandbox_mode`` is accepted by the parser; its runtime
  effect was not separately proven (would require a paid model call).
- Project ``.codex/agents/`` is NOT discovered by 0.171.0 (0 roles in
  ``prompt-input`` with only that dir present) — install globally via
  CODEX_HOME, or accept the limitation.
- A malformed TOML in the agents dir is silently ignored by ``doctor``;
  validate exports with TOML parsing (our tests do) before installing.

AntiGem: no public agent-file schema; the manifest is a staged proposal
for Jarvis team definitions.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .registry import AgentRegistry, AgentSpec, RegistryError

PLATFORMS = ("opencode", "codex", "antigem")
ALL_TOOLS = ("read", "write", "test", "shell", "network", "git-read")


def agent_prompt(spec: AgentSpec) -> str:
    """The shared instruction body for an agent, limited to its context scope."""
    lines = [
        f"You are {spec.name}, ASH's {spec.specialization} specialist.",
        spec.description,
        f"Focus on: {', '.join(spec.capabilities)}.",
        f"Allowed context: {', '.join(spec.context_scope)}.",
        "Use only the context provided for this task; never request credentials, "
        "secrets or unrelated project data.",
        "Report what you actually did and verified; never claim a test passed "
        "unless you ran it.",
    ]
    return "\n".join(lines)


def tool_permissions(spec: AgentSpec) -> dict:
    """Explicit allow/deny for every canonical tool (default deny)."""
    return {tool: spec.allows_tool(tool) for tool in ALL_TOOLS}


def render_opencode_markdown(spec: AgentSpec) -> str:
    frontmatter = [
        "---",
        f"description: {json.dumps(spec.description)}",
        "mode: subagent",
        "tools:",
        *(f"  {tool}: {str(allowed).lower()}" for tool, allowed in tool_permissions(spec).items()),
        "---",
    ]
    return "\n".join(frontmatter) + "\n\n" + agent_prompt(spec) + "\n"


def opencode_config_fragment(specs) -> dict:
    """``agents`` JSON fragment using only keys this build honours.

    Verified on opencode v2.5.1 (2026-12-14): ``description``, ``mode``,
    ``model`` and ``system`` take effect; ``prompt``, ``tools`` and
    ``permission`` are ignored. Tool enforcement therefore lives in the
    markdown files; the fragment carries identity + system prompt only.
    """
    return {
        "agents": {
            spec.id: {
                "description": spec.description,
                "mode": "subagent",
                "system": agent_prompt(spec),
            }
            for spec in specs
        }
    }


def _toml_string(value: str) -> str:
    # A JSON string literal is a valid TOML basic string for these values.
    return json.dumps(value, ensure_ascii=False)


def render_codex_toml(spec: AgentSpec) -> str:
    sandbox = "workspace-write" if spec.allows_tool("write") else "read-only"
    return "\n".join([
        f"name = {_toml_string(spec.id)}",
        f"description = {_toml_string(spec.description)}",
        f"model_reasoning_effort = {_toml_string('medium')}",
        f"sandbox_mode = {_toml_string(sandbox)}",
        f"developer_instructions = {_toml_string(agent_prompt(spec))}",
        "",
    ])


def antigem_manifest(specs) -> dict:
    return {
        "schema": 1,
        "platform": "antigem",
        "source": "ash-workforce",
        "canonical": "automation/workforce/definitions.json",
        "agents": [
            {
                "id": spec.id,
                "name": spec.name,
                "description": spec.description,
                "specialization": spec.specialization,
                "capabilities": list(spec.capabilities),
                "tools": tool_permissions(spec),
                "context_scope": list(spec.context_scope),
                # Delegation stays off until the orchestrator milestone grants it.
                "delegation": {"can_delegate": False, "max_children": 0},
            }
            for spec in specs
        ],
    }


def license_manifest(registry: AgentRegistry) -> dict:
    """Attribution for every agent, including license and pinned source version."""
    return {
        "schema": 1,
        "generated_from": "automation/workforce/definitions.json",
        "agents": [
            {
                "id": spec.id,
                "source": spec.source,
                "license": spec.license,
                "source_version": spec.source_version,
                "version": spec.version,
            }
            for spec in registry
        ],
        "imported_sources": [],
    }


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def export_platform(registry: AgentRegistry, platform: str, out_dir) -> tuple:
    """Render one platform into ``out_dir/<platform>`` and return the files written."""
    if platform not in PLATFORMS:
        raise RegistryError(f"unknown platform: {platform}")
    specs = registry.by_harness(platform)
    root = Path(out_dir).resolve()
    target = (root / platform).resolve()
    if target != root and root not in target.parents:
        raise RegistryError("export target escapes the output directory")

    written = []
    if platform == "opencode":
        for spec in specs:
            written.append(_write(target / f"{spec.id}.md", render_opencode_markdown(spec)))
        written.append(_write(
            target / "agents.fragment.json",
            json.dumps(opencode_config_fragment(specs), indent=2) + "\n",
        ))
    elif platform == "codex":
        for spec in specs:
            written.append(_write(target / f"{spec.id}.toml", render_codex_toml(spec)))
    else:
        written.append(_write(
            target / "agents.json",
            json.dumps(antigem_manifest(specs), indent=2) + "\n",
        ))
    return tuple(sorted(written))


def export_all(registry: AgentRegistry, out_dir) -> dict:
    """Export every platform plus the license manifest; returns files by name."""
    result = {platform: export_platform(registry, platform, out_dir) for platform in PLATFORMS}
    root = Path(out_dir).resolve()
    result["license"] = (_write(
        root / "LICENSE_MANIFEST.json",
        json.dumps(license_manifest(registry), indent=2) + "\n",
    ),)
    return result


def installed_platform_hint(platform: str, home=None) -> str:
    """Where a platform would read its config from, for documentation only."""
    home = Path(home or os.path.expanduser("~"))
    return {
        "opencode": str(home / ".config" / "opencode"),
        "codex": str(home / ".codex"),
        "antigem": "AntiGem app (Jarvis teams when enabled)",
    }[platform]
