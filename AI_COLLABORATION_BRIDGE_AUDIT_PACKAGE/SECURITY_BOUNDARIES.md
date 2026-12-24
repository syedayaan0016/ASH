# Security Boundaries and Authorization Flows (observed)

## 1) UI / local server boundary (`ash_ui/server.py`)

- **Network exposure:** loopback-only bind (`ALLOWED_HOSTS` 127.0.0.1/::1/localhost); server refuses non-loopback host.
- **Session auth:** per-server random `ash_session_token` (`secrets.token_urlsafe`), required via `X-ASH-Token` for `/api/*` (except explicit payment-order capability flow). Missing/invalid => 401.
- **Daemon control auth:** separate `ash_control_token` (regex-validated) for `/api/server/shutdown`; requires matching instance id and loopback peer checks.
- **Cross-site/origin controls:** blocks cross-site fetches; validates `Origin` against loopback host/port; rejects cross-origin.
- **Content-type/method controls:** POST requires `application/json`; disallowed methods return 405.
- **Rate limits:** per-path in-memory rate limiter (`_take_api_limit`) for chat/images/payments/tasks/memory/conversations/mcp endpoints.
- **Order-scoped payment capability:** HMAC-derived capability per order id (does not expose session token); used for Razorpay checkout/verify/cancel/retry flows.
- **Audit:** security-relevant events recorded via `core/security_audit.py` (`_audit`).
- **No secret echo:** repo connect returns safe repo dict without token; payment config returns presence flags, not key material.

## 2) MCP execution boundary (`mcp_hub/*`)

- **Permission model (`mcp_hub/permissions.py`):** READ auto; WRITE requires approval unless explicitly auto-approved; PUBLISH/PAYMENT/DESTROY never auto-approved. Unknown tools default to WRITE. Capability hint may raise but never lower permission.
- **Orchestrator (`mcp_hub/orchestrator.py`):** plans validated (deps/cycles), per-step permission classification, approvals required via `ApprovalRequired`; upstream high-risk-screened output cannot flow into non-read action; rate limit per server; bounded retries; audit/monitor events.
- **Transport (`mcp_hub/transport.py`):** HTTP uses stdlib opener, refuses redirects, no-proxy for loopback, response size cap, timeout; stdio uses `subprocess.Popen` argv list (no shell), env allowlist, bounded queue/stderr.
- **Config/registry (`mcp_hub/registry.py`, `config/mcp_servers.json`):** credentials referenced as `${ENV}` (not stored in config); missing env reported; public views redact secrets. Dirty-tree hardening added URL host allowlist, unknown-key rejection, stdio command/cwd validation, header/env/permission checks (SAGE verdict: PARTIALLY VERIFIED; see defects).
- **Sensitive gap:** MCP config is a privileged local control plane; command allowlist is structural, not a strict binary allowlist. No collaboration-level per-agent execution gateway exists.

## 3) Proposal/automation safety boundary (`automation/safety.py`, `automation/approval.py`)

- Proposal file writes constrained to `automation/proposals/` with extension allowlist and traversal/symlink/absolute-path checks.
- Approval decisions persisted in state file under `automation/state/`; atomic writes + file lock; apply only approved proposals.
- Core modification helper denies direct core modification (`check_core_modification`).

## 4) Provider/secret boundary (`providers/*`)

- Provider secrets read from env vars; registry/status expose metadata/availability, not secret values.
- Request errors sanitized/redacted (`sanitize_error`); cooldown/quota state local.
- Paid/free/local policy flags (`ASH_LOCAL_ONLY`, `ASH_FREE_ONLY`, etc.) enforced in router/provider selection logic.
- Real provider network calls are opt-in in tests (`ASH_LIVE_TESTS=1`); default tests mock/fake requests.

## 5) Persistence boundary

- Security audit: `automation/logs/security.jsonl` append-only, fixed event names/outcomes, 0700 dir / 0600 file.
- Conversation store: atomic JSON, 0700 dir / 0600 files, in-process lock; shared state lock.
- SQLite stores (orders/ledger/image history): local files with owner-only modes where implemented.
- No collaboration DB/store exists.

## 6) Missing boundaries required by bridge architecture

- No `collaboration/` task/message/verdict schema validation.
- No per-agent identity/authentication for cloud agents.
- No task-scoped local execution gateway with repo-root capability allowlist for bridge requests.
- No SAGE verdict engine enforcing reviewer!=author / evidence hash recomputation.
- No `/api/collaboration/*` authorization surface.
