# ASH AI Collaboration Bridge — Security Model

Date: 2026-12-24 · Status: Phase 1 specification (pending SAGE security review).
No production credentials, provider keys or owner tokens appear in this document.

## 1. Trust boundaries

| Boundary | Rule | Enforcement point |
|---|---|---|
| Loopback HTTP → bridge API | Per-server session token (`X-ASH-Token`), Host allowlist, same-origin / `Sec-Fetch-Site` check, JSON-only POST, 16 KB body cap, per-path rate limits, fixed security audit events | `ash_ui/server.py` (`_session_authorized`, `_host_allowed`, `_reject_cross_site`, `_take_api_limit`, `_audit`) |
| Cloud agent → ASH | Structured, versioned messages only. Never shell, filesystem, provider keys, internal tokens or owner sessions. Untrusted text is redacted and wrapped before any model consumption | `collaboration/protocol.py`, `mcp_hub/security.py` (`redact_mapping`, `screen_untrusted`), `collaboration/gateway.py` |
| ASH → local executor | Explicit capability allowlist, repo-root restriction, sensitive-path deny list, bounded timeout and output, fixed-shape audit log | `collaboration/gateway.py`, `core/security_audit.py` (`record_security_event`) |
| TITAN/SAGE → verification | Gate roles cannot self-approve; only SAGE role may write verdicts; author != reviewer | `collaboration/sage.py`, `shared/policies/sage-gate.md`, `shared/agents/sage.json` |
| Bridge → provider network | Reuses `providers.llm` eligibility: `ASH_FREE_ONLY`, `ASH_LOCAL_ONLY`, `ASH_PREFER_LOCAL`, cooldowns, quota and paid-provider safety. No direct HTTP calls from bridge modules | `collaboration/providers.py` → `providers/llm.py`, `providers/quota.py` |

## 2. Reused security primitives (no parallel security stack)

- `mcp_hub/permissions.py` — `PermissionLevel`, `classify_tool`, `PermissionPolicy`, `ApprovalRequired`, `PermissionDenied`. Unknown capabilities default to at least `WRITE` (approval required); `PUBLISH`, `PAYMENT`, `DESTROY` are never auto-approved.
- `mcp_hub/security.py` — `redact_secrets`, `redact_mapping`, `screen_untrusted` (prompt-injection wrapping), `validate_arguments`, `safe_output_path`, `ensure_private_file` (0600).
- `automation/safety.py` — `check_proposal_path`, `iter_proposal_files` (no symlink escape), `check_core_modification` (direct core modification disabled).
- `core/security_audit.py` — `record_security_event(event, outcome)`, fixed shape `{at, event, outcome}` with no payloads, prompts or identifiers.
- `core/state_lock.py` — shared in-process re-entrant lock; collaboration SQLite uses its own transaction lock and never holds `state_lock` across provider calls.
- `shared/policies/permissions.md`, `shared/policies/sage-gate.md`, `shared/agents/{titan,sage}.json` — single source of truth for role ceilings and gated actions.

## 3. Local Execution Gateway controls

1. **Capability allowlist (default deny):** `read_file`, `list_files`, `status`, `inspect_diff`, `lint`, `run_tests`. Every callable is static; no shell string is accepted from a message.
2. **Repository root restriction:** paths must be relative, normalized, resolved without following symlinks outside the repo root (`PROJECT_ROOT`), and re-checked with `Path.resolve().relative_to(ROOT)`.
3. **Sensitive-file protection (deny list):** `.env`, `.env.*`, `.git/**`, `memory/**`, `config/identity.json`, `config/github_tokens.json`, `automation/state/**`, `*.key`, `*.pem`, `*.p12`, `*.jks`, and any symlink or path escaping root.
4. **Resource limits:** bounded path length, bounded bytes read, bounded command output, bounded wall-clock timeout, no recursive unlimited walks, no background processes spawned by gateway.
5. **Approval gating:** destructive, publish, payment, credential and git operations are never auto-approved; they require explicit owner authorization recorded in `automation/state/approvals.json`.
6. **Audit:** every execution and denial emits `record_security_event` with fixed event names (`collab.gateway_exec`, `collab.gateway_denied`, `collab.self_approval_denied`, `collab.secret_redacted`) and stores a redacted execution record in the collaboration DB.

## 4. Persistent memory privacy

- SQLite DB at `automation/state/collaboration.db` (override `ASH_COLLABORATION_DB`), created 0600 in a 0700 directory; no secrets stored; all message text passes `redact_mapping` before insert.
- Schema versioned via `PRAGMA user_version`; migrations are additive and zero-dependency.
- Query endpoints cap result counts and never return raw `.env` contents, provider keys, session tokens or owner credentials.

## 5. SAGE independence

- SAGE verdicts require: `reviewer == "sage"` (or an explicitly designated independent external SAGE reviewer), `author != reviewer`, evidence bundle present, and independent verification of file hashes/permission checks/test results.
- A task never moves to `VERIFIED` from a `completion_report` alone; completion requires `REVIEW_REQUIRED` followed by a SAGE verdict.
- Unavailable verification is classified `UNVERIFIED` — never `VERIFIED`.

## 6. Out of scope / known constraints

- No hosted/public deployment mode is enabled; the API is loopback-only.
- MCP config remains privileged (prior SAGE finding: no URL/command allowlist); the collaboration gateway does not expose MCP config editing.
- Android WebView / on-device performance validation remains blocked on browser authentication; honest status until verified.
