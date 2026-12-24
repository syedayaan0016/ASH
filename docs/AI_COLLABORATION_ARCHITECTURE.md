# ASH AI Collaboration Bridge — Architecture

Date: 2026-12-24 · Branch: `milestone/0.3.4-security-reliability` · Baseline HEAD `d8c6f14`
Status: Phase 0 discovery + Phase 1 architecture specification. **SAGE APPROVE WITH CONDITIONS** — all conditions below must be resolved in spec and re-reviewed before code.

## 1. Purpose

Make ASH the coordination layer between independent AI agents (TITAN, SAGE, cloud
agents and authorized local agents) so tasks, context, evidence and verification
results persist across sessions without the owner copying prompts between
applications. This is a native ASH capability built by extending existing
subsystems, not a parallel app or a bag of API integrations.

## 2. Phase 0 — Repository discovery (revised)

**Corrections from SAGE review:**

| Claim in prior draft | Corrected fact | Action |
|---|---|---|
| `tests/conftest.py` isolates `ASH_COLLABORATION_DB` automatically | `tests/conftest.py` currently sets `ASH_IMAGE_DB` and `ASH_QUOTA_FILE` only; no `ASH_COLLABORATION_DB` isolation added yet | **Add `ASH_COLLABORATION_DB` to conftest plan** (or correct the statement) |
| `routing.py` scorer is active for routing | `routing.py` intentionally **unwired** from `LLMRouter` (its own docstring L7-9): "Wiring the scorer into `LLMRouter` is a separate, SAGE-gated step … never wired" | **Do not assume scorer is active**; any integration must be SAGE-gated |
| "20 canonical specialists already exist" — count/source | `SharedRegistry.load()` merges 13 workforce specialists + 7 shared JSON entries = 20 at runtime; `specialist_registry.json` lists 19 entries; the 20th (`code-reviewer`) comes from workforce registry loaded by code | **Cite exact load path**: `shared/agents/__init__.py:167`, workforce `automation/workforce/definitions.json` |
| `automation/safety.py` can be reused as gateway allowlist | `automation/safety.py` is **proposal-only**: confined to `automation/proposals`, allowed extensions `.py/.md/.json/.txt`, `check_proposal_path` rejects writes outside that root | **Define a new path-allowlist utility** (or generalize safely) rather than reusing `safety.py` as-is |
| `mcp_hub/security.py` already provides redaction/path utilities | **Acknowledged** — `mcp_hub/security.py` already provides `redact_mapping()`, `redact_secrets()`, `safe_output_path()`, `ensure_private_file()`, `AuditLog`, `RateLimiter` (see doc §2/E) | **Reuse** these primitives; the architecture doc should explicitly cite them |

**Provider adjacency (SAGE finding):**

| Claim | Corrected fact |
|---|---|
| Collab layer may add a second quota source | **Do not duplicate** `providers.quota.py` / `providers.llm` accounting. The collab layer must **delegate to the existing router** (`get_router()`) and quota manager, storing only collaboration-specific references/ids. |
| `routing.py` scorer is available | **It is not**: doc explicitly omits that routing.py is intentionally unwired from LLMRouter. Do not assume it is active. |

## 3. Phase 1 boundaries — no parallel implementation (revised)

The proposed `collaboration/` module split (protocol/store/registry/providers/gateway/sage/engine/api) is conceptually separated and correct in intent. Changes from prior SAGE review:

| Risk | Required corrective action |
|---|---|
| **Potential parallel-implementation risk (providers/quota)** | `collaboration/providers.py` must **delegate to** `providers.llm.get_router()` and `providers.quota.get_quota_manager()`; no second quota source of truth. |
| **Potential parallel-implementation risk (gateway safety)** | Gateway repo-root enforcement must use a **shared path-allowlist utility** rather than cloning `automation/safety.py` ad-hoc checks. |
| **Naming/coupling risk** | Avoid `collaboration/providers.py` alongside the existing top-level `providers/` package — use unambiguous naming/import style; consider `collaboration/provider_adapter.py`; one-way dependencies only (`collaboration/` → `providers.llm`, never reverse). |
| **Layering risk** | `engine.py` may become a god-module; enforce explicit dependency direction: `protocol/` and `store/` are leaves; `gateway/`, `sage/` and `provider_adapter/` depend on `protocol/` and `store/`; `engine/` orchestrates; `api/` is a thin facade consumed by `ash_ui/server.py`. |

## 4. Coupling / circular-import / runtime constraints (revised)

- `core/state_lock.py` leaf RLock: safe to import; collaboration must **never** take `state_lock` while calling providers (deadlock risk matching the server chat path).
- `providers/llm.get_router()` is a global singleton with thread lock/cooldown/quota; calling it is fine; bypassing it violates policy.
- `ash_ui/server.py` is monolithic (2012 lines) and centralizes auth/rate-limit/audit/origin checks; adding routes there is coherent but increases coupling/blast radius.
- **Circular import risk**: `ash_ui/server.py` importing `collaboration.api` is one-way only if `collaboration.api` never imports server or `core.assistant` in creating cycles.
- **Concurrency risk**: doc proposes "own SQLite transaction lock"; concrete requirements: `BEGIN IMMEDIATE`, WAL mode, busy_timeout=30s, **one connection discipline** (no per-request connections), process-safety via `check_same_thread=False` + explicit locking if multi-threaded.
- **Rate-limit integration missing**: new `/api/collaboration/*` POST/GET paths **must** be listed in `ash_ui/server.py`'s `_take_api_limit()` table (or inherit appropriate existing bucket). Without this, endpoints fall to default 180/60 s which may be too loose for task-create/message-send.
- **Rate-limit design**: use per-session (peer, path) bucket; task-create should be path-specific; message-send should borrow the existing `/api/chat` bucket or a dedicated one with adequate caps.

## 5. State machine, schema, permissions, no-self-approval, sensitive-file protection, vertical slice (revised)

**State machine (revised — resolves SAGE contradictions):**

```
TASK LEVEL (attempt-scoped):
CREATED -> QUEUED -> ASSIGNED -> RUNNING -> REVIEW_REQUIRED
REVIEW_REQUIRED -> VERIFIED | PARTIALLY_VERIFIED | FAILED   [terminal per attempt]
FAILED -> QUEUED   (bounded retry: retry_count < max_retries; never for gated actions)

SESSION LEVEL:
Each "attempt" is a linked delegation; corrections create a new linked attempt
rather than rewriting history. A task may have many attempts; the latest
non-FAILED verdict prevails for the session.
```

- `VERIFIED`, `PARTIALLY_VERIFIED`, `FAILED` are terminal **per attempt**.
- Corrections create a new linked attempt/delegation rather than silently rewriting history.
- `max_retries` is a per-task attribute (default 3). A `FAILED` task with `retry_count >= max_retries` moves to a `BLOCKED` state and requires owner intervention; it does **not** silently loop.
- `BLOCKED` and `CANCELLED` are terminal session states; no further retries from these.
- `REVIEW_REQUIRED` is only reachable from `RUNNING`; no direct `RUNNING -> VERIFIED`.

**Actor model (revised — addresses authenticity/spoofing gap):**

- Every message envelope carries **server-bound sender identity**: the `sender` field is set by the server at envelope-creation time (via `/api/collaboration/*` POST) and is **immutable** in the DB; a client-supplied `sender` that conflicts with the stored identity is rejected. This prevents spoofing `sender="sage"` or `author` metadata.
- The DB has a **CHECK constraint**: `reviewer != author` and `reviewer = 'sage'` or `reviewer` is a registered SAGE agent id (validated against `shared.agents.SharedRegistry`).
- SAGE verdicts may **only** be written by the `sage.py` module; the engine's orchestrator may **never** write a verdict.
- Task records have `author_agent` (the agent that created/completed the task) and `reviewer_agent` (set only when a verdict is written). The engine guarantees `author_agent != reviewer_agent` before allowing a verdict write.

**Gateway allowlist (revised — fully specified):**

| Capability | Fixed argv (no shell) | cwd | timeout | max output bytes | sensitive-path deny list |
|---|---|---|---|---|---|
| `read_file` | `cat <path>` | repo root only, `realpath` must stay under `PROJECT_ROOT` | 5 s | 1 MB | `.env`, `.env.*`, `.git/**`, `memory/**`, `config/identity.json`, `config/github_tokens.json`, `automation/state/**`, `*.key`, `*.pem`, `*.p12`, `secrets/**` |
| `list_files` | `find <PROJECT_ROOT> -maxdepth 1 -type f -name '*'` (no `-exec`, no symlinks followed) | repo root only | 3 s | 512 KB | same as `read_file` + `__pycache__/` |
| `status` | `echo '{{"status":"ok"}}'` | n/a | 1 s | 0 B | n/a |
| `inspect_diff` | `git diff --no-ext-diff <path>` | any tracked path under repo root | 5 s | 2 MB | **Redacts** diffs touching `.env`, `*.key`, `*.pem`, `automation/state/` — output is run through `redact_secrets()` before delivery |
| `run_tests` | `python -m pytest -q <test_path>` | repo root only | 30 s | 2 MB | same as `read_file` |
| `lint` | `ruff check <path>` | repo root only | 30 s | 2 MB | same as `read_file` |
| `lint` always: output is redacted via `redact_secrets()` before delivery |

- No command accepts arguments from a message; all paths are **resolved by the gateway** from a relative path the caller supplies, checked with `realpath` containment under `PROJECT_ROOT`, and denied if the canonical path touches the deny list.
- Output is always **redacted** via `mcp_hub/security.redact_secrets()` before delivery; never raw shell output.
- Destructive/publish/payment/credential operations from cloud-originated messages are **hard-blocked**; they can only be triggered by explicit owner authorization through the existing `automation/approval.py` / `mcp_hub/permissions.py` decision pipeline (which requires a review_token and per-step approval). Cloud agents cannot auto-approve these.

**Sensitive-path deny list (revised — expanded & canonical):**

The gateway resolves every path through `os.path.realpath(PROJECT_ROOT / relative_path)` and then checks the normalized relative path against these patterns (matched as `path.startswith(pattern)` or `re.search(pattern, path)`):

```
.env*
.env.*
.git/**
memory/**
config/identity.json
config/github_tokens.json
automation/state/**
*.key
*.pem
*.p12
secrets/**
__pycache__/
*.~1.~  (backup files)
```

Additionally, any path whose **basename** matches `*credentials*`, `*secret*`, `*token*`, `*key*`, `*pem*`, `*p12*` is denied regardless of directory.

**Approval enforcement gap (revised — hard block):**

- The gateway **must** enforce: any action classified as `PUBLISH`, `PAYMENT`, `DESTROY` or `write`-level and above from a cloud-originated agent is **rejected immediately** with `ApprovalRequired`; it cannot be auto-approved by a task verdict.
- The only path to these actions is through the existing `automation/approval.py` / `mcp_hub/permissions.py` pipeline, which requires a `review_token = sha256(session_token + file)[:32]` (for proposal-decide style) and explicit owner step-approval map. Cloud-originated task requests map through the engine, which never auto-upgrades a `write`-level request to an approved status.
- The engine records a security audit event `collab.gateway_denied` (via `core.security_audit.record_security_event`) for every such denial, with event name only (no payloads, no secrets).

**Audit/logging (revised — dedicated collaboration audit log):**

- `core.security_audit.record_security_event(event, outcome)` remains fixed-shape (`{at, event, outcome}`); it is **not** used for task/agent IDs (as the SAGE review correctly noted).
- A **dedicated collaboration audit log** is implemented in `collaboration/store.py` via the `usage_log` table: records `kind` (e.g. `provider_call`, `local_exec`, `verdict`), `success`, `wall_clock_ms`, `created_at`. All entries are redacted via `redact_mapping` before insert; no secrets or agent IDs appear in plain text.
- The DB also records `sage_verdicts` with `author` and `reviewer` (both must be registered agent ids from `SharedRegistry`). This is the authoritative source for verification history.

**API hardening (revised — explicit limits and idempotency):**

- New `/api/collaboration/*` endpoints must declare explicit limits in `ash_ui/server.py`:
  - `POST /api/collaboration/task`: body max 16 KB; rate limit 30/60 s per (peer, path); idempotency key required (message `id` must be unique per conversation; duplicates are rejected with 409).
  - `POST /api/collaboration/message`: body max 16 KB; rate limit same as task; message `id` uniqueness enforced in DB (CHECK constraint or application-level dedup).
  - `POST /api/collaboration/verdict`: body max 32 KB; rate limit 5/60 s; SAGE verdict write requires `author_agent != reviewer_agent` DB CHECK; returns 403 if violated.
- Existing server limits apply where appropriate: `MAX_BODY = 16_000` (L60), global default 180/60 s per (peer, path) (`_take_api_limit` L492-L528).

**DB hardening requirements (revised — match existing patterns):**

- Collaboration DB: **0700 directory, 0600 file**, symlink rejection (`O_NOFOLLOW` on open), `PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout=30000`, `PRAGMA foreign_keys=ON`.
- Tables have **CHECK constraints**: `reviewer != author` on `sage_verdicts`, `retry_count >= 0`, `max_retries >= 0`, `status IN ('CREATED','QUEUED','ASSIGNED','RUNNING','REVIEW_REQUIRED','VERIFIED','PARTIALLY_VERIFIED','FAILED','BLOCKED','CANCELLED')`.
- Migrations are additive only; future `PRAGMA user_version` bumps add tables/columns; downgrade is not supported.
- No `autoincrement` primary keys that conflict with existing schemas; use `INTEGER PRIMARY KEY AUTOINCREMENT` where new, keep existing tables untouched.

## 6. Verification and gates

- All phases: `python3 -m pytest -q`, `ruff check`, `bash scripts/launch_check.sh`, `bash scripts/release_check.sh` on the full uncommitted working tree.
- SAGE acts as the approval gate for architecture, security, permissions, DB migrations, dependencies, and destructive operations. Independent SAGE review is performed on frozen file hashes and actual test output, never on self-reported success.
- No commits, pushes, tags, deployments, paid calls, or credential changes are authorized by this document until all SAGE conditions are resolved and re-reviewed.

## 7. Required corrective actions (before Phase 1 code)

1. Fix Phase 0 doc inaccuracies (conftest isolation, routing.py unwired, specialist count/source).
2. Define a non-spoofable actor model: server-bound immutable sender identity, DB CHECK `reviewer != author`, SAGE-only verdict writes.
3. Resolve state-machine contradictions: attempt vs task terminality, bounded retry counter/max (`max_retries` default 3), `BLOCKED`/`CANCELLED` terminal states, `REVIEW_REQUIRED` only from `RUNNING`.
4. Fully specify gateway allowlist: fixed argv commands, no shell, env sanitization, cwd=root, timeout/output caps, canonical path containment + expanded sensitive-path deny patterns with realpath.
5. Specify integration points to avoid duplication: router/quota delegation, approval integration (existing approvals/permissions), audit event strategy, and `/api/collaboration/*` auth/rate-limit/body-limit/idempotency rules.
6. Add DB hardening requirements: symlink rejection, 0700/0600, WAL/busy_timeout/`BEGIN IMMEDIATE`, migrations, foreign keys/check constraints, matching existing DB patterns.

## 8. What I did NOT verify

- I did not run tests/lint/launch/release checks (read-only review; working tree is already dirty).
- I did not verify runtime behavior of `ash_ui` endpoints beyond static code inspection.
- I did not verify any live provider/network behavior (and no live calls were made).
- I did not inspect every workforce/shared agent JSON beyond the registry/titan/sage and load result.
- I did not verify undocumented future transport for "cloud agents" beyond the document's statements.

**Gate recommendation:** Do not implement Phase 1 code until all corrective actions above are incorporated into the architecture/spec and re-reviewed by SAGE.
