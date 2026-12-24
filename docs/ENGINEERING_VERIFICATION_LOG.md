# ENGINEERING VERIFICATION LOG (standalone)

Date: 2026-12-22 (Asia/Dubai)
Author: OpenCode agent (Grok-role verification lane; independent, no source edits)
Branch/worktree: `milestone/0.3.4-security-reliability` @ `d8c6f14` (`d8c6f143899e8c86a5925fcef8296d688b8fa6ee`)
Worktree state at audit: dirty — 38 modified tracked + 53 untracked = 91 entries, 0 staged. No commit/push/reset/clean performed.

## 1) Baseline / attribution evidence

- `git status --short`: 91 entries (38 `M`, 53 `??`), no deletions.
- `git branch --show-current`: `milestone/0.3.4-security-reliability`.
- `git log -1 --oneline`: `d8c6f14 Update agent-state: CI green on f6fe667`.
- Handoff: `docs/engineering/PARALLEL_WORK_HANDOFF.md` (untracked) reserves exactly 3 TITAN files: `providers/routing.py`, `tests/test_route_decision.py`, `docs/engineering/PARALLEL_WORK_HANDOFF.md`. It states Grok may only create new standalone doc files and must not modify existing files.
- Attribution limit: no GROK-named git author/branch/ref found. Uncommitted work cannot be reliably attributed from git; split below is evidence-based by path/workstream.

## 2) Gates / tests (independent evidence)

| Check | Command | Result |
|---|---|---|
| Full tests | `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q` | PASS — 895 passed, 3 skipped (115.12s). (Earlier independent run in same session: 895 passed, 3 skipped, 105.41s.) |
| Targeted risky tests (SAGE subagent run) | `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q` (targeted set) | PASS — 349 passed, 3 skipped (61.08s); post-run `git status` unchanged. |
| `scripts/launch_check.sh` | `PYTHONDONTWRITEBYTECODE=1 bash scripts/launch_check.sh` | PASS — compile/tests passed, UI smoke 200 on `/`, `/js/app.js`, `/api/status`, `/api/trace`, `/api/payments/config`. |
| `scripts/release_check.sh` | `PYTHONDONTWRITEBYTECODE=1 bash scripts/release_check.sh` | PASS — version 1.0.1, tag `v1.0.1` ancestor of HEAD. |
| Full ruff (project default rules) | `ruff check core automation providers ash_ui payments dev.py ash.py` | FAIL — 145 errors (FURB167/I001/TRY004/BLE001/S110...; 72 fixable). |
| Ruff as launch_check uses it | `ruff check ... --select F401,F541,E9` (script) | PASS (narrow gate by design). |
| `compileall` without proposal exclude | `python -m compileall -q core automation providers ash_ui payments dev.py ash.py` | FAIL on ignored/untracked `automation/proposals/test_race_title.py` and `update_init_to_expose_safe_divide_e18202b7.py` (SyntaxError); launch_check excludes `automation/proposals/` and passes. |

## 3) Workstream split (proposed; owner/SAGE confirmation needed)

- **WS-A TITAN (evidenced, isolated):** `providers/routing.py`, `tests/test_route_decision.py`, `docs/engineering/PARALLEL_WORK_HANDOFF.md`. Pure unwired scorer; no I/O/deps; tests pass.
- **WS-B Security/payments/owner-portal:** `owner_portal/server.py`, `payments/{gateway,razorpay,webhook_server}.py`, related tests, `core/state_lock.py`, parts of `providers/{llm,registry}.py`, `core/assistant.py`.
- **WS-C Assistant/providers/streaming/router:** `core/assistant.py`, `providers/llm.py`, `providers/registry.py`, `core/context_engine/`, `core/token_optimizer/`, routing/streaming/provider tests.
- **WS-D MCP hub (high-risk execution surface):** `mcp_hub/*`, `config/mcp_servers.json`, MCP tests/support, `ash_ui/server.py` MCP endpoints, `pyproject.toml` `mcp_hub*` packaging.
- **WS-E Repo intel / design intel / shared adapters-skills:** `core/repo_intel/*`, `core/design_intel/*`, `adapters/*`, `shared/*`, related tests/docs.
- **WS-F Chat UX/conversations/frontend/streaming UI:** `frontend/*`, `ash_ui/server.py`, `ash_ui/daemon.py`, `ash.py`, `core/conversation_store.py`, chat/streaming tests.
- **WS-G Docs/CI/packaging metadata:** `.github/workflows/test.yml`, `Dockerfile`, `pyproject.toml`, scripts, docs, agent-state, changelog/readme/android manifest.

## 4) Read-only security review (sampled)

Scope reviewed (code inspection): `ash_ui/server.py` auth/rate-limit and handlers for `/api/mcp/*`, `/api/repos/*`, `/api/token-optimizer/*`, `/api/conversations/*`; `mcp_hub/{service,orchestrator,permissions,security,transport}.py`; `core/repo_intel/repo_manager.py` (connect path).

| Finding | Class | Evidence | Risk / note |
|---|---|---|---|
| Global API auth gate present | VERIFIED | `do_GET`/`do_POST` enforce `_session_authorized()` + rate limit; POST enforces origin/content-type checks; shutdown uses control token; payment actions separately authorized. | Baseline control preserved. |
| MCP tool permission/approval model exists | VERIFIED | `mcp_hub/permissions.py` classifies unknown as WRITE (not READ); never-auto levels include PUBLISH/PAYMENT/DESTROY. `mcp_hub/orchestrator.py` returns `waiting_approval` on `ApprovalRequired`; `call_tool` routes through orchestrator. | Design control present. |
| MCP stdio transport executes subprocesses | VERIFIED | `mcp_hub/transport.py` uses `subprocess.Popen` for MCP server processes. | Intended capability but high-risk execution surface; config/server trust boundary must be reviewed. |
| MCP endpoints input-validated (basic) | PARTIALLY VERIFIED | Server validates server/tool name regex, task id, approvals map shape, plan step count <=50, request length; `/api/mcp/call` rejects bad types. | No full fuzz/abuse review; relies on orchestrator/service for deeper enforcement. |
| Repo connect stores token server-side, does not echo token | PARTIALLY VERIFIED | `connect_repository()` validates via GitHub API, stores token under lock, returns safe dict without token. | Needs full review of `_normalize_repo`/path confinement/SSRF/clone destination controls. |
| Token optimizer chat/benchmark endpoints call local modules with user-controlled payloads | PARTIALLY VERIFIED | Handlers validate basic types and catch errors; `/api/token-optimizer/chat` passes messages/model/params to router. | Needs review for resource exhaustion/cost/routing side effects; local-first but still execution surface. |
| Conversation endpoints | PARTIALLY VERIFIED | Actions validated (`new/open/delete/rename`), delete requires `confirm`; uses conversation store lock/sync in stream path. | Needs full store/path review. |
| Large unaudited surface remains | FAILED (coverage) | New MCP/repo/token-optimizer/conversation endpoints and many new modules not fully line-reviewed. | Block for bulk integration. |

## 5) SAGE decisions (background subagent)

- SAGE audit verdict: TITAN evidenced 3-file bundle PASS WITH CONDITIONS; GROK BLOCKED (no evidenced deliverable); unattributed remainder BLOCKED for bulk integration.
- SAGE priority call: **D, B, A (defer C)**. C (mass ruff autofix across dirty in-flight files) **NOT acceptable now** (provenance/regression risk).

## 6) Approved / not approved (current)

- **Approved for isolated candidate (conditions):** WS-A only (`providers/routing.py`, `tests/test_route_decision.py`, `docs/engineering/PARALLEL_WORK_HANDOFF.md`) — keep unwired; SAGE wiring review required; owner approval required before commit.
- **Not approved:** bulk integration of 91-entry dirty tree; any GROK-attributed claim without evidence; commits/pushes/destructive cleanup.

## 7) Required next corrections (safe order)

1. Owner confirms workstream ownership/split (A–G) and base branch (`master` requested elsewhere vs actual `milestone/0.3.4-security-reliability`).
2. Isolate WS-A for SAGE package/commit candidate (no wiring).
3. Security review deep pass for WS-D/WS-E endpoints (MCP execution boundaries, repo clone/path/SSRF controls).
4. Reconcile agent-state/handoff drift with evidence.
5. Revisit full-ruff cleanup only on split/clean workstream (not mass-autofix on mixed dirty tree).

## 8) Notes

- No existing source files modified by this lane; this file is a new standalone doc.
- `.env` exists locally (ignored, not tracked) — do not commit.
- Stale prunable worktree noted: `/data/user/0/ai.antigem/files/usr/tmp/opencode/ash-commit-test` (`58a9494`, detached).
