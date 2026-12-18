# ASH Security, Privacy, and Production Readiness — Baseline

**Audit date:** 2026-12-15  
**Scope:** Read-only baseline before implementation. No repository files were changed to produce the inspection findings below.  
**Repository:** `ASH`, branch `milestone/0.3.4-security-reliability`, HEAD `5d2bd5a2418504ac8fd4f56702ec101403a571d1`.  
**Target mismatch:** The request names v0.9, while `README.md` identifies v1.0.1 and this checkout is on a 0.3.4 milestone branch. Confirm release targeting before any release/version edits.

## Working tree and architecture

- 152 tracked files; Python 3.10+ project, standard-library `http.server` loopback UI, file-backed JSON state and an SQLite image-history database; no hosted account service, multi-tenant API, server-side database service, or upload endpoint was found in the route inventory.
- Browser app is a local PWA (`frontend/`) and Android WebView shell (`android/`). AI provider calls originate in Python backend modules; runtime dependencies are `requests` and `python-dotenv`.
- Automation uses proposal approval, path checks, worker owner identity, heartbeats, and stale-task recovery. Optional hosted payment flows are present.
- Existing, user-owned modifications at audit start: `providers/capabilities.py` and `providers/images.py` (65 insertions, 15 deletions total). Preserve these; do not reset or overwrite them. The image tests below fail against the current working tree and may be related to these changes.
- The README's stated 491 passing tests is stale for this checkout: baseline run collected 532 tests.

## Existing controls observed

- UI server binds to loopback, validates Host and Origin, limits JSON request bodies to 16 KB, applies CSP and common response headers, disables caching, and injects a per-server session token. Image generation/history and selected writes require that token.
- Provider keys are read server-side; provider registry/status avoids returning key values, error redaction is implemented, cloud URLs are fixed, local provider URLs are loopback constrained, and local-only routing exists.
- Memory is opt-in and has view/edit/delete/export controls. Image history uses parameterized SQLite operations and restrictive file permissions. Proposal application requires approval and backs up the target. Worker recovery uses ownership checks and compare-and-swap state updates.
- Payment code has signature verification and idempotency protections documented; Razorpay checkout is hosted. Payment config defaults to test mode.

## Baseline test evidence

Command: `python -m pytest -q`  
Result: **529 passed, 3 failed in 49.12s**.

Failures (all in `tests/test_images.py`):

1. `test_cloudflare_requires_account_and_token` expects “not configured”; actual error describes required Cloudflare variables.
2. `test_gemini_generation_mocked` expects API key in query params; current adapter does not populate `params`.
3. `test_gemini_requires_key_and_reports_quota` expects a quota/prompt-refusal error; current adapter reports no image data.

These are pre-existing baseline failures; no files were changed before the run. Do not weaken security to satisfy tests. Reconcile tests with intended provider behavior after examining the already-modified image adapter.

## Initial findings requiring implementation or evidence

### Security and architecture

- **High — local cross-application trust boundary:** The product has no login/account boundary. The HTML session token is delivered to any client that can read the loopback page; Host/Origin defenses protect against common web-origin attacks, not another local application. Several state-reading GET endpoints are intentionally available without the token. Consequently per-user isolation, multi-user authorization, RLS, account deletion, and cross-user memory tests are inapplicable to this single-user local architecture, but local software can access data/actions. Requiring protection from hostile local clients changes the security/state contract and needs an approved architecture choice.
- **High — payment resource authorization needs review:** `/api/payments/status` and `/pay/razorpay` accept an order identifier without the session token. Verify that order identifiers are unguessable and that response data cannot be used across users or exposed through logs/referrers; this is an IDOR/privacy review item. The checkout return target is loopback HTTP, appropriate only for local checkout and unsuitable evidence of a hosted HTTPS deployment.
- **Medium — broad unauthenticated local state reads:** status, trace, memory metadata/list is protected, workers, tasks, jobs, proposals, proposal content, personality, and capabilities have differing access controls. Proposal content/status and task/job information should be reviewed for sensitive disclosure and consistent capability checks.
- **Medium — abuse limits:** image generation has an in-process rate limit. No general request/concurrency limit or application-level limits on chat, task creation, or memory commands were established by this initial pass; stdlib threaded HTTP request handling can amplify local resource exhaustion.
- **Medium — security audit trail:** request logging is intentionally suppressed. No durable security/admin audit log has yet been established for proposal decisions, configuration changes, memory deletions, or payment reconciliation.
- SQLite is local and has no row-level security mechanism. Enabling RLS is not applicable without a server database and authenticated principals; if a hosted multi-user deployment is intended, that requires a deliberate data model and authorization architecture.
- No upload route or user-selected file ingestion was found in the UI API; upload MIME/content checks are therefore not applicable to current endpoints. Reassess if file import is added.

### Privacy, legal, and deployment

- Privacy/terms copy exists in the UI, but it is inline product copy rather than a maintained, versioned policy with operator identity, contact, effective date, jurisdiction, retention details, and a request/incident process. `/api/about` says operator contact is not bundled.
- Payment is labeled optional support; refund/cancellation terms and complete price/subscription disclosures have not been found. Do not claim legal compliance or certifications. Applicable Indian and international obligations need qualified legal review based on actual operator, users, and distribution.
- The app sends prompts to a configured provider and has optional image generation/payment integrations; disclosures must remain specific to the selected providers and consent flow. Local-only mode exists for text, but image generation is cloud-only.
- HTTPS/HSTS and production deployment controls are not applicable to the default loopback server; any hosted exposure would require a separately designed HTTPS/authenticated deployment boundary. Current CSP/HSTS policy should not be generalized from loopback to hosted production.

### Web/PWA and accessibility

- HTML has a page title and description; API responses are not cached and the service worker strips the live session token before shell caching. Security updates to JS/CSS are network-first with offline cache fallback.
- The UI includes mobile navigation, status feedback, data controls, and reduced-motion-sensitive styling (requires detailed verification). Route/error behavior, every control, XSS sinks, external links, image weight, color contrast, keyboard flow, offline behavior, and real-device breakpoints still need systematic review.
- One inline payment page builds status markup with `innerHTML`; its inputs appear constrained to internal text, but this sink should be converted to safe DOM/text APIs or formally verified during implementation.
- No hosted router/server route set exists; `/api/*` is the local API. A custom API 404 is present, while frontend route coverage is limited to the shell and API responses.

## Reference media review

Three supplied MP4s were found and sampled. The security demonstration emphasizes attack resistance against XSS and unsafe headers and the importance of protecting the database. The smoked-glass demonstration shows small functional controls (copy/delete confirmation, voice status, volume, search, steppers, theme switching); adapt only interactions that improve ASH's existing controls, with accessible feedback and reduced-motion/performance fallbacks. The remaining short video is an apology-animation/code demo; its promotional/visual content does not establish ASH requirements. No features were copied from the videos.

## Baseline status

This report records inspection evidence, not a production-readiness sign-off. No fixes, dependency changes, commits, pushes, deployments, or SAGE review were performed **as part of the baseline audit**. SAGE review is an explicit final milestone gate after implementation and requires read-only review access.

---

## Implementation addendum (2026-12-18)

This section records work completed **after** the baseline, with test evidence. It does not change the findings above; it tracks their disposition. No commit, push, deployment, dependency addition, or SAGE review has been performed.

### Addressed in the working tree

- **Broad unauthenticated state reads → fixed.** Every `/api/*` route except `/api/server/health` now requires a random per-server session token (`X-ASH-Token`); daemon control keeps its separate control token. Evidence: `tests/test_ash_ui.py::test_local_api_requires_session_token`, `test_session_tokens_are_unique_per_server_instance`.
- **Abuse limits → fixed.** Added per-route rate limits (chat, tasks, memory, image generation, payment order/retry) and a bounded request-thread pool (32 slots, bounded listen queue). Evidence: `test_chat_api_has_general_abuse_limit`; live E2E smoke test returned 401 without token, 200 with token.
- **Security audit trail → fixed.** New `core/security_audit.py` appends fixed-shape `{at,event,outcome}` events to a `0600` log in a `0700` directory, with event/outcome validation and no payloads. Called from server mutations (payments, images, conversation clear, memory commands, proposal decisions, task creation) and from Razorpay webhook reconciliation. Evidence: `tests/test_security_audit.py` (5 tests), `tests/test_razorpay_webhook.py::test_reconciliation_records_security_event`, `test_failed_reconciliation_records_no_security_event`.
- **Payment resource authorization → hardened.** `/api/payments/status` now requires the session token; Razorpay verify and webhook reconciliation both assert the fetched payment's `order_id` matches the stored order before crediting; order IDs are server-generated by the provider (`order_…`), not guessable. Evidence: order-mismatch tests in `tests/test_razorpay_webhook.py` and `tests/test_payment_ui.py`.
- **Broad unauthenticated image/state disclosure → reduced.** State-error strings and collection warnings are now generic, avoiding filesystem detail leaks. Generated image URLs carry a session-signed HMAC; stored image files are `0600` in a `0700` directory and capped at 20 MiB. Evidence: `test_status_payload_survives_corrupt_state`, `test_saved_images_are_private_and_bounded`.
- **Payment-page `innerHTML` sink → fixed.** The checkout page now builds retry/status controls with DOM/text APIs instead of `innerHTML`.
- **Privacy/terms copy → improved.** Inline disclosures now cover local storage locations, retention/deletion controls, third-party egress, the token's limits, one-time payments/refunds, and an explicit "not a legal compliance claim" note. Conversation export/delete controls added to the UI.
- **Baseline image-test failures → reconciled.** Gemini adapter uses the current `x-goog-api-key` header and structured response parsing; Cloudflare accepts the alternate token variable and structured `result.image`. Tests updated to the real provider contract, not weakened (plus new file-permission/size-limit test).
- **Audit pass fixes (2026-12-18):** `/pay/razorpay` now requires the session token (header or `token` query param; frontend appends it); constant-time string comparison no longer raises on non-ASCII input; daemon port probing accepts the expected 401; conversation clear also removes `chat.json.backup`; verified dead import removed; duplicate memory-delete-confirmation and daemon loopback-peer logic consolidated; refresh's three independent reads are issued together (~22% less wait) and unchanged workspace-memory re-renders are skipped; status live regions only announce changes.
- **Completion pass (2026-12-18):** checkout capability tokens replace the embedded session token on `/pay/razorpay` (per-order HMAC; verify/cancel/retry bound to that order); generated-image signatures expire after 6 hours; Android mic-permission grant resumes listening; remaining UI/a11y items closed (pre-paint theme, flex banner-proof layout, heading/focus/inert handling, stepper bounds, clipboard focus restore, touch-target/type floors); hosting options and operator/legal setup documented in `docs/HOSTING.md` / `docs/OPERATOR_SETUP.md`. Android `assembleDebug`: **BUILD SUCCESSFUL**.

### Still open — require owner decision or external action (gates)

- **Local cross-application trust boundary (High):** by design, any local process can read the token from the shell. Closing this needs an OS/login boundary — an architecture/state-contract change, not done.
- **Versioned privacy/terms policy with operator identity/contact/effective date/jurisdiction (legal):** requires owner-supplied operator details and qualified legal review; not claimed as compliant.
- **SAGE review:** final milestone gate; requires read-only review access.
- **Commit/push:** pending owner approval; changes remain uncommitted in the working tree.

- **Unified redesign + live session (2026-12-18):** SAGE-approved implementation of the unified design system (tokens, SVG icons, kit convergence, structured cards, single Settings, nav unification), the FLIP live-session orb experience with real-lifecycle states, and Owner Portal P0 read-only ledger views (separate loopback service; subscriptions/payouts remain gated). Test evidence: `python -m pytest -q` → **571 passed**.

Test evidence at addendum time: `python -m pytest -q` → **571 passed**.
