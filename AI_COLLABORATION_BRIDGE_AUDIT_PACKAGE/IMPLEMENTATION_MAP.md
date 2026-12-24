# Implementation Map — AI Collaboration Bridge

Baseline: `milestone/0.3.4-security-reliability` @ `d8c6f143899e8c86a5925fcef8296d688b8fa6ee` (dirty worktree; see `STATE/`).

## 1) Bridge components requested by SAGE evidence mission

| Required component | Actual implementation files (bridge) | Reused existing components (actual files) | Test evidence | Status |
|---|---|---|---|---|
| Agent registry (runtime collaboration registry) | **NONE** (`collaboration/` missing) | `shared/agents/__init__.py` (`SharedRegistry.load`, `SpecialistSpec`); `shared/agents/*.json` (20 specs incl. `titan.json`, `sage.json`); `automation/workforce/registry.py`; `automation/workforce/definitions.json` | `tests/agent_compatibility/test_registry.py`, `tests/agent_compatibility/test_adapters.py`, `tests/agent_compatibility/test_handoffs.py`, `tests/agent_compatibility/test_skills.py`, `tests/test_workforce.py`, `tests/test_workforce_orchestration.py` (all passed in component log) | **PARTIAL (foundation only).** Shared registry exists; no bridge runtime agent registry/state, no enable/disable/provider-ceiling persistence for collaboration. |
| Provider adapters | **NONE** (no `collaboration/providers.py`) | `providers/llm.py` (`LLMRouter.chat/stream`, adapters, retry/cooldown/redaction); `providers/registry.py` (metadata/availability/policy); `providers/quota.py` (QuotaManager/store); `providers/capabilities.py`; `providers/routing.py` (unwired scorer) | Mocked/hermetic: `tests/test_providers.py`, `tests/test_hybrid_providers.py`, `tests/test_hybrid_router.py`, `tests/test_provider_streaming.py`, `tests/test_provider_registry.py`, `tests/test_route_decision.py`. Real-provider opt-in: `tests/test_live_provider_contract.py` (skipped by default; 3 skipped in `TEST_LOGS/live_provider_tests_default.log`) | **PARTIAL (foundation only).** Adapter/router/quota stack exists; no collaboration `ProviderRequest/ProviderResponse` contract, no bridge usage ledger, no bridge routing surface. |
| Orchestrator | **NONE** (no `collaboration/engine.py`) | `automation/task_manager.py` (job/task state); `automation/orchestrator.py` / `automation/background_dev.py` (existing dev automation); `mcp_hub/orchestrator.py` (MCP plan execution with approvals) | `tests/test_task_manager.py`, `tests/test_orchestrator.py`, `tests/test_background_dev*.py`, `tests/test_mcp_orchestrator.py` | **PARTIAL (different orchestrators exist).** No collaboration state machine (CREATED→...→VERIFIED) implemented. |
| Schemas | **NONE** (no `collaboration/protocol.py`) | `mcp_hub/protocol.py` (JSON-RPC/MCP message helpers); `shared/prompts/shared-prompt-format.md`; ad-hoc JSON payloads in server/provider tests | `tests/test_mcp_hub.py` / MCP protocol coverage; no bridge schema tests | **MISSING.** No versioned collaboration envelope/state-transition schema. |
| Persistence | **NONE** (no `memory/collaboration.db`, no `collaboration/store.py`) | SQLite patterns: `payments/orders.py`, `payments/ledger.py`, `providers/image_history.py`; JSON: `core/conversation_store.py`; locks: `core/state_lock.py` | `tests/test_orders.py`, `tests/test_payment_ui.py` (indirect), `tests/test_image_history.py`, `tests/test_conversation_store.py` | **MISSING for bridge.** Existing stores are for other domains. |
| Execution gateway | **NONE** (no `collaboration/gateway.py`) | `automation/safety.py` (`check_proposal_path`, proposal-root confinement); `automation/approval.py` (proposal review/apply gate); `mcp_hub/permissions.py` + `mcp_hub/security.py` + `mcp_hub/orchestrator.py` (capability/approval/rate-limit/redaction) | `tests/test_safety.py`, `tests/test_approval.py`, `tests/test_mcp_hub.py`, `tests/test_mcp_orchestrator.py` | **MISSING as bridge gateway.** No allowlisted local capability gateway for cloud-agent requests; existing controls are proposal/MCP scoped. |
| Authentication | **NONE for bridge** (no bridge auth model) | ASH UI loopback session/control auth: `ash_ui/server.py` (`_session_authorized`, `X-ASH-Token`, `_server_control_authorized`, origin/CSRF/rate limits, order-scoped pay capability); `ash_ui/daemon.py` control token handling | `tests/test_ash_ui.py`, `tests/test_server_auth.py`, `tests/test_daemon.py`, `tests/test_payments.py` (auth-related paths) | **PARTIAL (existing UI auth only).** No per-agent/per-task collaboration authn/authz model. |
| SAGE verification gateway | **NONE** (no `collaboration/sage.py`) | Policy/spec only: `shared/agents/sage.json` (gate_role, read/git-read), `shared/policies/sage-gate.md`, `shared/policies/permissions.md`, `shared/prompts/sage.system.md` | Registry tests confirm SAGE gate role exists; no verdict engine tests | **MISSING.** SAGE is a role/policy definition, not an automated verification gateway. |

## 2) Architecture doc vs actual tree

| Architecture claim (`docs/AI_COLLABORATION_ARCHITECTURE.md`) | Evidence |
|---|---|
| "New package `collaboration/` ..." | `ls collaboration` => missing (`EVIDENCE/bridge_absence_presence.txt`). |
| "SQLite DB `memory/collaboration.db`" | `ls memory/collaboration.db` => missing. |
| "Extends ... `/api/collaboration/*`" | No `api/collaboration` matches in source (`EVIDENCE/bridge_absence_presence.txt`). |
| "Status: Phase 0 discovery + Phase 1 architecture specification..." | Matches doc header; no Phase 1 code modules found. |
| "No code was committed..." | Doc is currently untracked (`?? docs/AI_COLLABORATION_ARCHITECTURE.md` in STATE). |

## 3) Existing-component implementation index (reused foundations)

| Area | Files | Notes / boundaries |
|---|---|---|
| Agent registry/specs | `shared/agents/__init__.py`, `shared/agents/*.json`, `automation/workforce/registry.py`, `automation/workforce/definitions.json` | Read-only shared registry merge; gate roles marked (`titan`, `sage`). No runtime collaboration state. |
| Provider adapters/router/quota | `providers/llm.py`, `providers/registry.py`, `providers/quota.py`, `providers/capabilities.py`, `providers/routing.py` | Uniform `chat()`/`stream()` adapters; cooldown/retry/redaction; quota persisted locally; routing scorer unwired. |
| MCP permission/orchestration | `mcp_hub/permissions.py`, `mcp_hub/orchestrator.py`, `mcp_hub/service.py`, `mcp_hub/security.py`, `mcp_hub/registry.py`, `mcp_hub/transport.py`, `mcp_hub/protocol.py` | READ auto; WRITE gated; PUBLISH/PAYMENT/DESTROY never auto-approved. Config validation hardened in this dirty tree (SAGE reviewed: PARTIALLY VERIFIED with findings). |
| Safety/approval | `automation/safety.py`, `automation/approval.py` | Proposal writes constrained to `automation/proposals/`; approval state machine/file locking. |
| Security audit | `core/security_audit.py` | Append-only fixed-shape local event log (0600/0700); no payloads. |
| UI auth/API boundary | `ash_ui/server.py`, `ash_ui/daemon.py` | Loopback-only bind; per-server session token; control token for shutdown; origin/fetch-site checks; content-type checks; rate limits; audit events. |
| Persistence patterns | `core/conversation_store.py`, `core/state_lock.py`, `payments/orders.py`, `payments/ledger.py`, `providers/image_history.py` | Atomic JSON + lock / SQLite WAL patterns; owner-only perms where implemented. |
