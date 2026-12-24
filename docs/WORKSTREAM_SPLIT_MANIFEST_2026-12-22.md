# Workstream Split Manifest (read-only proposal)

Date: 2026-12-22
Baseline: `milestone/0.3.4-security-reliability` @ `d8c6f14` (`d8c6f143899e8c86a5925fcef8296d688b8fa6ee`)
Dirty tree: 91 pre-existing entries + 1 standalone log created this lane = 92 `git status --short` entries. No commits/pushes/clean.

Purpose: make the mixed dirty tree reviewable by isolating coherent slices. This is a manifest only (no file moves, no deletes).

## WS-A — TITAN evidenced scorer bundle (isolated candidate)
**Owner/evidence:** `docs/engineering/PARALLEL_WORK_HANDOFF.md` reserves exactly these 3.
- `providers/routing.py` (new)
- `tests/test_route_decision.py` (new)
- `docs/engineering/PARALLEL_WORK_HANDOFF.md` (new)
**Status:** SAGE PASS WITH CONDITIONS (keep unwired; SAGE wiring review before integration; owner approval before commit).
**Risk:** low (pure/no I/O/not wired). 

## WS-B — Security/payments/owner-portal hardening
- `owner_portal/server.py`
- `payments/gateway.py`, `payments/razorpay.py`, `payments/webhook_server.py`
- `tests/test_owner_portal.py`, `tests/test_payments.py`, `tests/test_razorpay.py`
- `core/state_lock.py`
- `providers/registry.py` (endpoint/guard parts; overlaps WS-C)
**Notes:** sampled hardening (webhook signature/mock secret handling, owner portal rate-limit/origin/constant-time token, provider guards, state lock). Needs focused SAGE security review.

## WS-C — Assistant/providers/streaming/router
- `core/assistant.py`, `providers/llm.py`, `providers/registry.py`
- `core/context_engine/__init__.py`
- `core/token_optimizer/{__init__,cache,estimator,fallback,reporter,selector,tracker}.py`
- `tests/test_providers.py`, `tests/test_hybrid_providers.py`, `tests/test_hybrid_router.py`, `tests/test_live_provider_contract.py`, `tests/test_ash_cli.py`
- `tests/test_context_engine.py`, `tests/test_provider_streaming.py`, `tests/test_streaming_assistant.py`, `tests/test_streaming_router.py`, `tests/test_token_optimizer.py`
**Notes:** large behavior surface (+408 llm.py, +305 assistant.py). Routing scorer wiring is NOT included (belongs to WS-A gate).

## WS-D — MCP hub / execution surface (high risk)
- `mcp_hub/*` (all files under dir)
- `config/mcp_servers.json`
- `tests/mock_stdio_mcp.py`, `tests/support_mcp.py`, `tests/test_mcp_catalog.py`, `tests/test_mcp_hub.py`, `tests/test_mcp_orchestrator.py`, `tests/test_mcp_ui.py`, `tests/test_github_mcp_config.py`
- `ash_ui/server.py` MCP endpoints (overlaps WS-F)
- `pyproject.toml` `mcp_hub*` packaging (overlaps WS-G)
**SAGE:** PASS WITH CONDITIONS for controlled local capability; config validation gaps VERIFIED (no URL host/command/cwd allowlist, unknown keys accepted); approval-binding PARTIALLY VERIFIED.

## WS-E — Repo intelligence / design intelligence / shared adapters-skills
- `core/repo_intel/*`, `core/design_intel/*`
- `adapters/ash/__init__.py`, `adapters/claude/*`, `adapters/codex/*`, `adapters/opencode/*`
- `shared/agents/*`, `shared/skills/*`, `shared/scripts/token_report.py`, `shared/policies/*`, `shared/prompts/*`
- `tests/test_repo_intel.py`, `tests/test_repo_intel_server.py`, `tests/test_design_intel.py`, `tests/test_ash_adapter.py`, `tests/agent_compatibility/*`
**SAGE:** `_normalize_repo` allowlist/length gap PARTIALLY VERIFIED (low–moderate hardening).

## WS-F — Chat UX / conversations / frontend / server UI
- `frontend/index.html`, `frontend/css/components.css`, `frontend/css/responsive.css`, `frontend/js/api.js`, `frontend/js/app.js`, `frontend/js/chat.js`
- `ash_ui/server.py`, `ash_ui/daemon.py`, `ash.py`
- `core/conversation_store.py`
- `tests/test_ash_ui.py`, `tests/test_chat_ux.py`, `tests/test_chat_stream_server.py`, `tests/test_conversation_store.py`, `tests/test_streaming_frontend.py`
**Notes:** large UI/API delta; manual WebView validation gate remains.

## WS-G — Docs / CI / packaging / release metadata
- `.dockerignore`, `.github/workflows/test.yml`, `.gitignore`, `Dockerfile`, `CHANGELOG.md`, `README.md`, `android/app/src/main/AndroidManifest.xml`
- `docs/API.md`, `docs/ARCHITECTURE.md`, `docs/DESIGN.md`, `docs/agent-state.md`
- `docs/AI_INFRASTRUCTURE_AUDIT.md`, `docs/DESIGN_INTELLIGENCE.md`, `docs/EXTERNAL_MCP_RESEARCH.md`, `docs/FREE_AI_ECOSYSTEM.md`, `docs/FREE_INFRASTRUCTURE_INVENTORY.md`, `docs/LAUNCH_READINESS.md`, `docs/MASTER_EXECUTION_PLAN.md`, `docs/MCP_CAPABILITY_MATRIX.md`, `docs/MCP_DEMO.md`, `docs/MCP_INSTALLATION.md`, `docs/MCP_INTEGRATION.md`, `docs/RELEASE_CLOSURE_1.0.1.md`, `docs/SAGE_AUDIT_PACKAGE.md`, `docs/SAGE_RELEASE_INVENTORY.md`, `docs/SAGE_REVIEW_CHECKLIST.md`, `docs/SECURITY_HARDENING.md`, `docs/STREAMING_DESIGN.md`, `docs/TOKEN_EFFICIENCY_REPORT.md`, `docs/UI_UX_AUDIT.md`
- `pyproject.toml`, `scripts/launch_check.sh`
- `docs/ENGINEERING_VERIFICATION_LOG.md` (this lane, standalone)
- `docs/WORKSTREAM_SPLIT_MANIFEST_2026-12-22.md` (this lane, standalone)

## Cross-cutting / overlap (must be resolved during isolation)
- `ash_ui/server.py` spans WS-D/E/F (MCP + repo + chat/conversation endpoints).
- `providers/registry.py` spans WS-B/C.
- `core/assistant.py` spans WS-B/C/F.
- `pyproject.toml` spans WS-D/G.
- `docs/agent-state.md` spans all (drifted; evidence corrected in verification log).

## Proposed isolation order (no commits implied)
1. WS-A only (clean cherry-pick candidate by file list).
2. WS-B (security hardening) after focused review.
3. WS-C (assistant/provider/streaming) after WS-B contracts settled.
4. WS-F (chat/conversation/UI) after WS-C.
5. WS-D (MCP hub) after security hardening + config policy.
6. WS-E (repo/design intel/adapters) after D/F boundaries reviewed.
7. WS-G (docs/CI/packaging) aligned per landed slice.

## Gates (unchanged)
- No commit/push/destructive cleanup/arch change/new deps/external services/credentials/spending without owner approval.
- SAGE review before scorer wiring and before MCP broader enablement.
- Real-device WebView validation external.
