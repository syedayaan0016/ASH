# Workstream Boundary Audit + Commit Plan (2026-12-25)

Baseline: `milestone/0.3.4-security-reliability` @ `d8c6f14` (dirty working tree, no commits).
Scope: audit real file/import boundaries against the 2026-12-23 readiness docs, resolve the
security-critical conditions first with bounded changes, and define an ordered commit plan.
No migrations, no wiring of new subsystems, no commits/pushes.

## 1. Actual dependency graph (static import audit)

| Group | Files (new/modified) | Cross-workstream imports found | Notes |
|---|---|---|---|
| WS-A TITAN scorer | `providers/routing.py`, `tests/test_route_decision.py`, `docs/engineering/PARALLEL_WORK_HANDOFF.md` | none (stdlib only) | Unwired; isolated candidate. |
| WS-B payments / owner portal | `payments/{gateway,razorpay,webhook_server}.py`, `owner_portal/server.py`, tests | `payments/webhook_server.py` -> `core.security_audit` (base, tracked) | No new cross-WS import. `core/state_lock.py` excluded and shared. |
| WS-B/C shared lock | `core/state_lock.py` | consumed by `core/assistant.py` (WS-C) and `core/conversation_store.py` (WS-F) | Must land before WS-C and WS-F. |
| WS-C assistant/providers/streaming | `core/assistant.py`, `providers/{llm,registry}.py`, `core/token_optimizer/*`, `core/context_engine/*`, tests | `core/context_engine/__init__.py` -> `core.repo_intel.{indexer,retriever}` (WS-E1), `core.compaction` (base); `core/token_optimizer/{fallback,selector}.py` -> `providers.llm` (same slice); `core/assistant.py` -> `core.state_lock` (shared) | WS-C depends on WS-E1 repo_intel and shared state_lock. `providers/registry.py` is shared with WS-B (already edited in same diff). |
| WS-D MCP hub | `mcp_hub/*`, `config/mcp_servers.json`, MCP tests | none outside `mcp_hub` package | Runtime integration happens only via `ash_ui/server.py` (WS-F) and packaging via `pyproject.toml` (WS-G). |
| WS-E1 repo intel | `core/repo_intel/*`, repo tests | none outside package (stdlib + `requests`) | WS-C context_engine imports E1; E1 does not import WS-C. |
| WS-E2 design intel | `core/design_intel/*`, test | none outside package | Independent. |
| WS-E3 adapters/shared | `adapters/*`, `shared/*`, tests | `adapters/*` -> `shared.agents`; `shared/agents/__init__.py` -> `automation.workforce.registry` (base); `shared/scripts/token_report.py` -> `core.token_optimizer.{estimator,reporter}` (WS-C) | Split E3 from E1/E2; token_report depends on WS-C. |
| WS-F chat UX / server | `ash_ui/server.py`, `ash_ui/daemon.py`, `ash.py`, `frontend/*`, `core/conversation_store.py`, tests | `core/conversation_store.py` -> `core.state_lock` (+ lazy `core.assistant`); `ash_ui/server.py` lazily imports WS-B (`payments.*`), WS-C (`core.token_optimizer`, `providers.*`), WS-D (`mcp_hub`), WS-E1 (`core.repo_intel`), `core.conversation_store` | Integration hub; must land after B/C/D/E1. |
| WS-G docs/CI/packaging | docs, CI, Dockerfile, `pyproject.toml`, scripts | `pyproject.toml` packages `mcp_hub*` (WS-D) | Also needs `shared*`/`adapters*`/`config/` packaging decision (currently not included). |

## 2. Shared files / integration conflicts

| File | Overlapping WS | Conflict / required sequencing |
|---|---|---|
| `ash_ui/server.py` | WS-B, WS-C, WS-D, WS-E1, WS-F | Single file carries all new endpoints (`/api/mcp/*`, `/api/repos/*`, `/api/token-optimizer/*`, `/api/conversations/*`, payment routes). Must be committed as WS-F integration after those modules exist. |
| `providers/registry.py` | WS-B, WS-C | Guard changes overlap provider routing; commit with WS-C only after B review, or split hunk in B. |
| `core/assistant.py` | WS-B (state_lock), WS-C, WS-F | Imports `core.state_lock`; conversation export/clear touches WS-F behavior; commit after shared lock. |
| `core/state_lock.py` | WS-B, WS-C, WS-F | Shared primitive; give it its own foundation commit or bundle with conversation_store before C/F. |
| `core/conversation_store.py` | WS-C, WS-F | Depends on state_lock and lazy assistant; commit with WS-F after shared lock. |
| `pyproject.toml` | WS-D, WS-G | `mcp_hub*` package inclusion + ruff config in one file; commit with WS-G/packaging after WS-D. |
| `tests/test_ash_ui.py` | WS-B, WS-C, WS-D, WS-E1, WS-F | End-to-end tests touch every endpoint; run in WS-F and as full regression gate. |
| `tests/test_repo_intel_server.py`, `tests/test_mcp_ui.py` | WS-D/WS-E1 + WS-F | API tests depend on server; server must exist (already in baseline HEAD) but imported modules must land. |
| `docs/agent-state.md` | all | Drifted; update last in WS-G with verified counts only. |
| `scripts/regression_check.sh` | unassigned | Untracked file created 2026-12-25 02:06 (not in 2026-12-22 manifest, not created by this audit). Owner must assign to WS-G or discard; do not bundle silently. |

Packaging gap: `pyproject.toml` includes `mcp_hub*` but not `shared*`, `adapters*`, or `config/`
(`config/mcp_servers.json` is loaded from `PROJECT_ROOT/config`). Resolve in WS-G/D packaging review.

## 3. Security-critical triage (priority order)

### Resolved in this bounded change set

1. **WS-D MCP config trust boundary** (`mcp_hub/registry.py`, `mcp_hub/transport.py`,
   `config/mcp_servers.json`, tests):
   - Unknown server keys and unknown top-level keys are rejected.
   - HTTP URLs must be http(s), have a valid host/port, contain no credentials/control chars,
     and use loopback or a host explicitly listed in top-level `allowed_hosts`
     (default config lists `mcp.context7.com`, `api.githubcopilot.com`, `stitch.googleapis.com`).
   - stdio command is validated (list/string rules, bounded args, no control chars, absolute or
     bare executable only, no `..`); `cwd` must be absolute without `..`.
   - headers reject CR/LF/colon/control chars; env keys match env var syntax; permissions
     accept only read/write/publish/payment/destroy; `enabled` must be bool; timeout finite.
   - `HttpTransport` independently rejects non-http(s) URLs (defense in depth).
   - Verification: MCP targeted suite `71 passed`.

2. **WS-E repo-name input hardening** (`core/repo_intel/repo_manager.py`,
   `tests/test_repo_intel.py`):
   - `_normalize_repo` rejects non-strings, extra `/`, traversal names, whitespace/control
     chars, and lengths over GitHub limits (owner <= 39 chars, repo <= 100 chars).
   - `_index_dir_for` re-validates components through `_normalize_repo` before path building.
   - Verification: WS-E targeted suite `77 passed`.

### Audited, no code change needed

- `providers/llm.py` S113 at lines 451/955: both calls pass `timeout` via `request_kwargs`
  (`timeout=timeout` / `timeout=DEFAULT_TIMEOUT`); static rule false positive, no change.
- `mcp_hub/transport.py` S310 remains a static finding on `opener.open`; URL scheme is now
  enforced at both config load and transport construction. No mass noqa added.

### Remaining security conditions (not yet verified/resolved)

- Deep review of MCP orchestrator approval-binding and `/api/mcp/*` handlers (still PARTIAL).
- WS-F manual WebView validation (external browser auth gate).
- WS-B payments/owner-portal focused SAGE security review before integration.
- Config file remains a trusted local control plane; command path allowlist is structural
  (absolute/bare, no traversal), not a strict binary allowlist. Tighten only if config becomes
  remotely writable.
- Report-only ruff gate remains; current tree count is **759** violations (730 pre-existing +
  new validation raise-message TRY003 findings in this change set; none mass-fixed).

## 4. Proposed clean commit plan (owner-approved only, no commits yet)

Order follows actual dependencies; each slice is independently testable.

1. **WS-A isolated scorer**: `providers/routing.py`, `tests/test_route_decision.py`,
   `docs/engineering/PARALLEL_WORK_HANDOFF.md`. Gate: SAGE wiring review before any use.
2. **WS-B payments/portal**: `payments/{gateway,razorpay,webhook_server}.py`,
   `owner_portal/server.py` + payment tests. Excludes `core/state_lock.py`,
   `providers/registry.py`, server wiring.
3. **Shared state lock**: `core/state_lock.py` (+ test additions if isolated) — dependency for
   WS-C/WS-F.
4. **WS-E1 repo intel**: `core/repo_intel/*` + repo tests (includes `_normalize_repo` fix).
5. **WS-C assistant/providers/streaming**: `core/assistant.py`, `providers/{llm,registry}.py`,
   `core/token_optimizer/*`, `core/context_engine/*` + tests. Depends on steps 3 and 4.
6. **WS-D MCP hub**: `mcp_hub/*`, `config/mcp_servers.json` + MCP tests (includes config
   validation hardening). Depends on SAGE verification of this audit slice.
7. **WS-E2/E3 design intel + adapters/shared**: `core/design_intel/*`, `adapters/*`, `shared/*`
   + tests. E3 token_report depends on step 5; `shared*`/`adapters*` packaging handled in step 8.
8. **WS-F chat UX/server integration**: `ash_ui/server.py`, `ash_ui/daemon.py`, `ash.py`,
   `frontend/*`, `core/conversation_store.py` + UI/chat/streaming tests. Depends on 2, 3, 5, 6, 7.
9. **WS-G docs/CI/packaging**: `.github/workflows/test.yml`, `pyproject.toml`, `Dockerfile`,
   `.dockerignore`, `.gitignore`, docs (including ruff report-only decision), README/CHANGELOG,
   Android manifest, scripts. Decide `scripts/regression_check.sh` ownership and
   `shared*`/`adapters*`/`config/` packaging before committing.

## 5. Verification evidence (this audit round)

- WS-D targeted: `tests/test_mcp_hub.py tests/test_mcp_orchestrator.py tests/test_mcp_ui.py
  tests/test_github_mcp_config.py tests/test_mcp_catalog.py` -> **71 passed**.
- WS-E targeted: `tests/test_repo_intel.py tests/test_repo_intel_server.py
  tests/test_design_intel.py tests/test_ash_adapter.py tests/agent_compatibility`
  -> **77 passed**.
- Full suite baseline re-run earlier this session: **895 passed, 3 skipped** (before these edits);
  full suite re-run required after SAGE review/fixes.
