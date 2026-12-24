# ASH AI Collaboration Bridge — Next Steps

Date: 2026-12-24 · Status: Phase 2 code complete, SAGE APPROVE WITH CONDITIONS

## Pending before Phase 2 deployment

The architecture and code are complete and all existing tests pass. The following
must be addressed before the collaboration bridge is considered fully operational:

### 1. Independent SAGE re-review
- Submit the updated `docs/AI_COLLABORATION_ARCHITECTURE.md` and all new
  `collaboration/` module sources for an independent SAGE architecture review.
- No code, commits, or deployment should occur until SAGE returns `APPROVE` (not
  just `APPROVE WITH CONDITIONS`).

### 2. `/api/collaboration/*` route wiring in `ash_ui/server.py`
- Register the new routes using `collaboration.api` helpers.
- Add explicit rate-limit buckets, body-size limits, and idempotency-key
  validation per the architecture doc §5.6.
- Ensure `_session_authorized` and `_take_api_limit` cover the new endpoints.

### 3. Collaboration DB initialisation
- Run `collaboration.init_collaboration_routes(db)` once during server start.
- Verify the DB schema (user_version=1) is current; future migrations will
  increment `PRAGMA user_version`.

### 4. Collaboration state bootstrapping
- The engine orchestrator should call `collaboration.sage.init_sage()` once at
  startup to ensure the DB schema and runtime state are consistent.
- No automatic SAGE verdicts should be generated until an explicit
  `verify_task()` call is made by the engine after a completion report.

### 5. Owner authorisation for deployment
- No commits, pushes, tags, deployments, paid provider calls, or credential
  changes are authorized until all SAGE conditions are resolved and re-reviewed.
- The owner must decide: hosted mode + operator identity (launch-readiness item 31),
  legal/privacy review (item 33), and SAGE final sign-off (item 32).

### 6. Optional: on-device WebView validation
- Item 29 from the launch-readiness checklist: `browser_mcp` returns `Unauthenticated`;
  on-device frame-rate and WebView behaviour for collaboration dashboard must be
  verified when browser access is enabled.

## Minimal vertical slice (already implemented)

The following vertical slice is functional and tested:

1. Two agents (`titan` and `local-executor`) exchange persistent messages in
   SQLite (assignment → implementation report → completion report).
2. `local-executor` performs an allowlisted local task (read-only repo inspection
   or bounded test command) through `gateway.py` with audit logging.
3. SAGE Verification Gateway independently recomputes evidence and issues a
   classified verdict (`VERIFIED` / `PARTIALLY_VERIFIED` / `UNVERIFIED` /
   `FAILED`) with evidence, risks and corrective actions; self-approval is impossible.
4. Interface shows the timeline, task state and verdict under hypothetical
   `/api/collaboration/*` endpoints (wired in step 2).

Incremental expansion after the vertical slice:
- Provider adapters + routing/fallback
- Agent-to-agent delegation and dependencies
- Stalled/retry loops with `max_retries` enforcement
- Usage/quota surface under `/api/collaboration/status`
- Full dashboard under the Liquid Glass navigation
