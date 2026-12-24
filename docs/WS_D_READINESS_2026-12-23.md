# WS-D Readiness — MCP hub (no-merge)

Date: 2026-12-23
Baseline: `milestone/0.3.4-security-reliability` @ `d8c6f14`
Rule: no merge by package isolation alone. WS-F untouched.

## Status
**TEST-GREEN; SECURITY-CONDITIONED. Not merge-ready without WS-F/packaging boundary review.**

## File ownership (proposed WS-D slice)
- `mcp_hub/__init__.py`, `agent_skill_catalog.json`, `capabilities.json`
- `mcp_hub/catalog.py`, `cli.py`, `client.py`, `discovery.py`, `monitor.py`, `orchestrator.py`, `permissions.py`, `planner.py`, `protocol.py`, `registry.py`, `results.py`, `router.py`, `security.py`, `service.py`, `studios.py`, `transport.py`
- `config/mcp_servers.json`
- `tests/mock_stdio_mcp.py`, `tests/support_mcp.py`
- `tests/test_mcp_catalog.py`, `tests/test_mcp_hub.py`, `tests/test_mcp_orchestrator.py`, `tests/test_mcp_ui.py`, `tests/test_github_mcp_config.py`

## Explicit exclusions / integration boundaries
- `ash_ui/server.py` MCP endpoints (`/api/mcp/*`, `_mcp_hub()` import/calls) — **WS-F integration hub**; do not touch for WS-D merge.
- `pyproject.toml` `mcp_hub*` packaging — **WS-G/packaging overlap**.
- `tests/test_ash_ui.py` may exercise MCP endpoints — WS-F/D boundary (SAGE note).
- `docs/MCP_*.md`, capability matrix/demo/install/integration docs — WS-G.

## Dependencies
- mcp_hub code imports: stdlib + internal mcp_hub modules only (no `core/providers/ash_ui/automation` imports verified).
- Runtime execution: stdio MCP uses configured subprocess command; HTTP uses configured URL. Config currently loopback + one local binary (`rea-mcp`).
- No new Python package deps.

## Security evidence (SAGE-reviewed)
- Command exec boundary VERIFIED: stdio uses `subprocess.Popen` argv list (no shell), env allowlist + explicit overrides. Config is trust/control plane.
- Config validation gap VERIFIED: no URL host allowlist, no command/path/cwd allowlist, unknown keys not rejected.
- HTTP protections VERIFIED/PARTIAL: redirect refused, loopback no-proxy, 8MB cap, timeout/SSE-JSON parsing; loader URL policy not strict allowlist.
- Approval gate binding PARTIALLY VERIFIED: classify_tool (unknown=WRITE), ApprovalRequired -> waiting_approval; call/run/resume go through orchestrator/service; resume double-claim guard.
- `_normalize_repo` gap is WS-E, not WS-D.

## Tests (actual)
- `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/test_mcp_catalog.py tests/test_mcp_hub.py tests/test_mcp_orchestrator.py tests/test_mcp_ui.py tests/test_github_mcp_config.py` → **68 passed**.

## Readiness decision
- Code/tests: green.
- Integration: **not merge-ready** until WS-F server boundary + WS-G packaging reviewed.
- Security: **PASS WITH CONDITIONS** (treat config privileged; add URL/command allowlist + unknown-key strictness before broader enablement).
