# WS-E Readiness — Repo/Design Intel + Adapters/Shared (no-merge)

Date: 2026-12-23
Baseline: `milestone/0.3.4-security-reliability` @ `d8c6f14`
Rule: no merge by package isolation alone. WS-F untouched.

## Status
**TEST-GREEN; BOUNDARY-COUPLED. Not merge-ready as one blob.**

## File ownership (proposed WS-E slice)

### E1 Repo intelligence
- `core/repo_intel/__init__.py`, `github_client.py`, `indexer.py`, `repo_manager.py`, `retriever.py`, `search.py`, `summarizer.py`, `symbols.py`
- `tests/test_repo_intel.py`, `tests/test_repo_intel_server.py`

### E2 Design intelligence
- `core/design_intel/__init__.py`, `__main__.py`, `lint.py`, `rules.py`
- `tests/test_design_intel.py`

### E3 Adapters / shared agent-skill-policy assets
- `adapters/ash/__init__.py`, `adapters/claude/{__init__.py,output/CLAUDE.md}`, `adapters/codex/{__init__.py,output/AGENTS.md}`, `adapters/opencode/{__init__.py,output/*.md}`
- `shared/agents/*.json`, `shared/policies/*.md`, `shared/prompts/*.md`, `shared/scripts/token_report.py`, `shared/skills/{__init__.py,__main__.py,skills_index.json}`
- `tests/test_ash_adapter.py`, `tests/agent_compatibility/*`

## Explicit exclusions / integration boundaries
- `ash_ui/server.py` repo endpoints (`/api/repos/*`) — WS-F integration hub.
- `core/context_engine/__init__.py` imports `core.repo_intel.*` — WS-C/E coupling.
- `shared/scripts/token_report.py` imports `core.token_optimizer` — WS-C coupling.
- Docs (`AI_INFRASTRUCTURE_AUDIT.md`, `DESIGN_INTELLIGENCE.md`, etc.) — WS-G.

## Dependencies
- repo_intel/design_intel: stdlib + internal package imports; repo_intel uses GitHub API/requests path in github_client (existing dep family) and local index/state paths.
- adapters/shared: mostly static assets + lightweight loaders; `shared/scripts/token_report.py` depends on WS-C token optimizer.
- No new Python package deps identified.

## Security/quality notes
- `_normalize_repo` in `core/repo_intel/repo_manager.py` lacks char/length allowlist (SAGE: PARTIALLY VERIFIED, low–moderate hardening gap). GitHub URL quoting/fixed base and single-component index dir mitigate traversal/SSRF.
- Token storage server-side; connect returns safe dict without token (verified in sampled code).
- Repo connect/index/refresh can hit external GitHub API (existing capability; gated by config/token/owner decisions).

## Tests (actual)
- `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/test_repo_intel.py tests/test_repo_intel_server.py tests/test_design_intel.py tests/test_ash_adapter.py tests/agent_compatibility` → **77 passed**.

## Readiness decision
- Code/tests: green.
- Isolation: **not one mergeable blob**. E1/E2/E3 can be prepared independently, but server wiring (WS-F), context_engine coupling (WS-C), and token_report coupling (WS-C) must be explicit.
- Security: E1 needs `_normalize_repo` hardening before broader exposure.