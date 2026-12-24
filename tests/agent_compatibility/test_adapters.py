"""Tests for client adapters: rendering produces secret-free, valid output."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from adapters.claude import render_claude_md
from adapters.claude import write_samples as claude_write
from adapters.codex import render_agents_agentes_md
from adapters.codex import write_samples as codex_write
from adapters.opencode import render_agent, render_all, write_samples
from shared.agents import SharedRegistry


@pytest.fixture
def registry():
    return SharedRegistry.load()


def test_opencode_render_agent(registry):
    titan = registry.get("titan")
    content = render_agent(titan)
    assert "TITAN" in content
    assert "## Gate role" in content
    assert "yes" in content
    assert "never bypasses the SAGE approval gate" in content
    assert not has_secret(content)
    assert spec_field(content, "description") == titan.description


def test_opencode_render_all_excludes_gates(registry):
    rendered = render_all(registry)
    ids = {name[:-3] for name in rendered}
    assert "titan" not in ids
    assert "sage" not in ids
    assert "backend-developer" in ids
    assert "frontend-developer" in ids
    assert "database" in ids


def test_opencode_write_samples_writes_repo_only(registry, tmp_path, monkeypatch):
    import adapters.opencode as opencode_mod
    monkeypatch.setattr(opencode_mod, "OUTPUT_DIR", tmp_path / "output")
    written = write_samples(registry)
    assert written
    for path in written:
        assert path.startswith(str(tmp_path))
        content = Path(path).read_text(encoding="utf-8")
        assert "---" in content  # frontmatter


def test_codex_render(registry):
    content = render_agents_agentes_md(registry)
    assert "# ASH Specialist Agents" in content
    assert "TITAN" in content and "SAGE" in content
    assert "backend" in content.lower() or "Backend" in content
    assert not has_secret(content)


def test_claude_render(registry):
    content = render_claude_md(registry)
    assert "# ASH Specialist Agents (Claude Code)" in content
    assert "TITAN must not bypass SAGE" in content
    assert not has_secret(content)


def test_codex_and_claude_write_samples_repo_only(registry, tmp_path, monkeypatch):
    import adapters.claude as claude_mod
    import adapters.codex as codex_mod
    monkeypatch.setattr(codex_mod, "OUTPUT_DIR", tmp_path / "codex")
    monkeypatch.setattr(claude_mod, "OUTPUT_DIR", tmp_path / "claude")
    codex_write(registry)
    claude_write(registry)
    assert (tmp_path / "codex" / "AGENTS.md").exists()
    assert (tmp_path / "claude" / "CLAUDE.md").exists()


_SECRET_RE = __import__("re").compile(
    r"(sk-(ant|proj|or|oai)[A-Za-z0-9]{8,}"
    r"|ghp_[A-Za-z0-9]{10,}"
    r"|github_pat_[A-Za-z0-9_]{10,}"
    r"|xoxb-[A-Za-z0-9-]{10,}"
    r"|AIza[A-Za-z0-9_-]{20,}"
    r"|\\$\{[A-Za-z_][A-Za-z0-9_]*\}"
    r"|(authorization|api_key|bearer)\s*[:=]\s*\S)",
    __import__("re").IGNORECASE,
)


def has_secret(text):
    return bool(_SECRET_RE.search(text))


def spec_field(content, field):
    for line in content.splitlines():
        if line.strip().lower().startswith(field + ":"):
            return line.split(":", 1)[1].strip()
    return None
