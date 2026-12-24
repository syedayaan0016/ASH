# ASH changelog

## Unreleased

- MCP diagnostics: a stdio server failure now includes the child's last
  redacted stderr lines (e.g. `node: No such file or directory` for REA)
  instead of only "closed its output"; stdio `env` templates are expanded
  when the child starts, and a missing `${VAR}` is reported by
  `missing_credentials()` like a missing header.
- MCP reconnect: a client that hits a transport error is now discarded
  before the retry, so the retry reconnects instead of reusing the dead
  connection (a crashed stdio server could never recover before).
- Provider capability truth: the registry's `streaming` flag now matches
  the adapters (OpenAI-compatible providers stream; Gemini, Anthropic and
  Ollama do not), enforced by a consistency test.
- Unified MCP integration hub (`mcp_hub/`): a standard-library MCP client for
  streamable HTTP (JSON and SSE) and stdio servers, a registry with
  environment-expanded credentials (never stored or displayed), parallel tool
  discovery with schema-drift detection, a capability router, a dependency-aware
  workflow orchestrator with bounded parallelism/retries/cancellation, an
  approval policy that always gates publishing, payments and deletion, output
  screening for prompt injection, JSON-schema argument validation, rate
  limiting, redacted audit logging, verified artifact collection and task
  history. Four studios (Development, Creative, Social, Automation) cover the
  TITAN plugin inventory. New `/api/mcp/*` routes and an Integrations screen in
  the Liquid Glass UI. Verified against 18 local servers (484 tools); REA,
  Android Automation and the disabled 2D Video Editing Studio are reported
  unavailable rather than assumed.
- Chat intelligence layer: safe DOM-built markdown (headings, lists, inline
  code, http(s)-only links), code blocks with Copy, per-message Copy,
  Regenerate on the latest reply, Retry after failures, a real typing state,
  Stop for in-flight replies (AbortController), in-conversation search that
  actually filters rows, text-file attachments capped below the server request
  limit, a 200-message DOM cap, and a read-only Intelligence & Infrastructure
  dashboard in Settings backed by `/api/infra/status` + `/api/capabilities`,
  and a workforce roster on the Agents screen (`/api/agents`) showing each
  role's tools/permissions and context scope next to running workers and
  not-yet-executed proposals.
- Multi-conversation history (owner-approved): `core/conversation_store.py`
  keeps named conversations as 0600 JSON files under `memory/conversations/`
  with an `active.json` pointer, migrates the existing `chat.json`, validates
  ids against path traversal, and switches the assistant's working context by
  rewriting `chat.json`. New `/api/conversations` routes (list, new, open,
  rename, delete with explicit confirmation) back a History panel in the chat
  header. The archive keeps up to 2000 messages per conversation while the
  assistant's working context and the UI list stay at the last 30; a shared
  state lock, journaled switching and overlap merging prevent a slow reply from
  overwriting a conversation switch.
- UI audit fixes: manual Reduce-motion now reaches all descendants, payment
  presence flags exposed by `/api/payments/config` (never key material), the
  agent bar is labelled as a workload split instead of progress, runtime state
  errors/divergences surface instead of reading as zeros, live mute label and
  `interrupted` orb and native-voice orb states corrected, top safe-area inset.
- Security hardening: Dockerfile creates the user before `COPY --chown`, the
  mock webhook fails closed without an explicit secret, Owner Portal login is
  throttled and rejects cross-site POSTs, webhook `Content-Length` is parsed
  defensively, Razorpay payment ids are validated before URL interpolation,
  `.dockerignore` excludes env variants/build/logs, CI token is read-only,
  the launch-check temp dir is unpredictable, and payment retry is gated on the
  Razorpay provider; regression tests added.
- Unified redesign (SAGE-approved, owner Option A): one token/glass system
  with inline SVG icons, motion tokens (no overshoot/infinite loops,
  transform-only progress), shared overflow navigation, Home status +
  Activity strips, single Settings screen (Reduce-motion switch, read-only
  Payments status, unified privacy copy), structured cards replacing JSON
  dumps, Images prompt pill + segmented pickers + consent switch, and a
  live voice session: the orb morphs from its dock over the preserved
  chat (520ms FLIP, reversed on exit) with real-lifecycle states
  (listening/processing/responding/speaking/interrupted/disconnected),
  captions, mute/end/keyboard controls, and generation-token interrupt
  handling. Reduced-motion (OS or manual) uses opacity-only transitions.
- Owner Portal P0 (`owner_portal/`): separate loopback-only, read-only
  ledger viewer with owner-token server-side sessions. No subscriptions,
  payouts, or live-mode controls (gated per docs/OWNER_PORTAL.md).
- Completion pass: Razorpay checkout now uses an order-scoped capability
  token (the session token is never embedded in the checkout page; payment
  verify/cancel/retry accept the capability bound to that order);
  generated-image URLs carry a 6-hour expiry; Android voice permission
  grants resume listening without a second tap; pre-paint light-theme
  restore (no dark flash) with `theme-color`/`color-scheme` sync; banner-
  proof flex app layout; screen-change focus, More-sheet inert/focus
  handling, stepper live value with bound disabling, clipboard focus
  restore, proposal-source loading state, shared memory-actions builder,
  larger tiny-type/touch-target floors, and a scrollable sub-340px tab bar.
- Hosting/operator docs: `docs/HOSTING.md` evaluates PocketBase, Oracle
  Cloud, Cloudflare, Coolify, and Umami against ASH's loopback/local-first
  constraints; `docs/OPERATOR_SETUP.md` lists the owner-supplied values
  required before any public deployment.
- Security fixes from the audit pass: `/pay/razorpay` now requires the session
  token (via `X-ASH-Token` header or `token` query parameter; the frontend
  appends it to the checkout URL); constant-time token/signature comparison
  no longer crashes on non-ASCII input; daemon port probing accepts the
  expected 401; conversation clear also removes `chat.json.backup`.
- Code-quality pass: removed a verified dead import, consolidated the
  duplicated memory delete-confirmation and daemon loopback-peer checks,
  skipped unchanged workspace-memory re-renders, parallelized the three
  independent refresh reads (~22% less wait), and stopped status live
  regions from re-announcing identical text.
- UI/a11y pass: light-theme overrides for the Smoked-Optical-Glass
  components, readable user bubbles and gradient button text, bubble text
  wrapping, themed static-glass fallback, summary/button touch targets,
  placeholder styling, More-sheet dialog semantics, refresh/personality
  busy states, removed dead code (`makeWave`, dead `settingsThemeToggle`
  lookup) and consistent conversation-clear confirm convention.
- Frontend correctness and accessibility: personality saves no longer wipe custom instructions (added a Custom field); browser TTS uses the configured volume on the first reply; the text-size control now scales the page; memory commands show feedback on the visible Memory screen and accept Enter; async screen loads are guarded against stale responses; checkout links are origin-restricted with `noopener,noreferrer`; added aria labels, a More-panel `aria-controls`, visible disabled states and reduced-motion handling.
- Local security hardening: per-server session token required on every `/api/*` route (except daemon control), per-route rate limits and a bounded request-thread pool, generic state-error messages, signed generated-image URLs, and owner-only permissions on memory/conversation/image/payment state files.
- Security audit log: fixed-shape `core/security_audit.py` events (no payloads) for payments, images, conversation/memory changes, proposal decisions, task creation and Razorpay webhook reconciliation, with direct unit tests.
- Payment authorization: `/api/payments/status` now requires the session token; verify and webhook paths assert the fetched payment's order matches the stored order before crediting.
- Chat export/delete: authenticated conversation export and confirmed clear endpoints plus UI controls; inline privacy/terms disclosures expanded with retention, egress and explicit non-compliance disclaimer.
- Provider adapters: Gemini image generation uses the current `x-goog-api-key` header and structured responses; Cloudflare accepts `CLOUDFLARE_WORKERS_AI_API_KEY`, validates the account ID, and parses structured image responses. Generated images are capped at 20 MiB.
- Hybrid free AI infrastructure: unified provider registry, adapters for
  Cloudflare Workers AI, SambaNova and llama.cpp, capability/quota/cooldown
  aware routing, `Retry-After` handling, local fallback, persistent quota
  accounting, local-only privacy mode, free-only routing and secret redaction.
- Security-audit remediation: explicit `--provider` requests now obey
  local-only, free-only, cooldown, capability and quota policy instead of
  bypassing it; quota read/write failures are reported as `quota_store_error`
  instead of silently losing usage; boolean flags accept `on/true/yes/1` and
  fail closed on unknown values; `Retry-After` is clamped to 1–3600 seconds;
  local-only and free-only modes gate image generation too.
- Audit follow-up: corrupt-quota events are now sticky and visible on the
  first status call via `quota_store_last_error`; quota-store warnings are
  throttled to one per provider until recovery; stale test counts in
  `docs/DESIGN.md` and `docs/FREEDOM.md` corrected.
- Mobile UI: floating six-item tab bar with safe-area insets, an accessible
  "More" panel sheet with full screen navigation, short transitions and
  keyboard-resizing viewport behaviour; Images now has a dedicated workspace.
- Local image workflow: provider-aware size choices and cost disclosures,
  explicit per-generation consent, a reusable local gallery, and authenticated
  image-history APIs backed by owner-only SQLite metadata. Confirmed deletion
  removes only the selected generated image and its history row.

## 1.0.1 — 2026-12-13

- Release identity: v1.0.1 at the Liquid Glass commit; tag v1.0.0 is
  withdrawn because it points at 6a14f9e and predates the Liquid Glass UI.


- Freedom Engine: user-controlled personality modes (casual, professional,
  direct, custom), configurable tone and profanity-as-style; separate
  auditable conversation policy; honest provider capability registry and
  OpenAI Images adapter using existing requests. Style never weakens safety
  or provider restrictions.

## 1.0.0 — 2026-12-13

- Razorpay real provider (TEST MODE): Orders API with server-side order
  creation, dedicated Checkout page with isolated CSP, server-side payment
  signature verification using the stored order id, HMAC webhook processing
  with raw-body verification, Razorpay payment reconciliation, atomic order
  state machine with duplicate-credit protection, additive ledger migration
  and payment-id dedupe. Mock and Stripe providers unchanged.
- Android shell: `ASHNative.openCheckout()` opens the local checkout page in
  the system browser; the WebView loopback filter and main CSP are unchanged.

## 1.0.0-rc1 — 2026-12-12

- Launch packaging: `ash` console script (`pip install .` then `ash` works
  anywhere), `dev` module included, CI matrix extended to Python 3.14.
- Payments (optional, hosted checkout only): Stripe and Razorpay
  adapters with a mock provider, HMAC webhook verification (Stripe
  replay window, Razorpay raw-body), idempotent privacy-minimal SQLite
  ledger, loopback-only webhook receiver and a `dev.py payments`
  status command. No card data is ever handled; test keys are
  enforced unless `ASH_PAYMENTS_LIVE=1`. See `docs/PAYMENTS.md`.
- License NOTICE file; README roadmap and limitations refreshed.
- Release identity: version 1.0.0-rc1 in `core`, `pyproject.toml` and the UI.
- License: the project is now Apache-2.0 (`LICENSE`, `pyproject.toml`).
- Native Android shell (`android/`, Kotlin WebView): hosts the local UI,
  bridges system speech recognition and text-to-speech as `window.ASHNative`,
  allows cleartext for loopback only and blocks non-loopback WebView
  requests. Debug APK built and verified on this device.
- Multi-agent orchestration: `automation/agents.py` defines planner, coder,
  reviewer and tester roles; `automation/orchestrator.py` plans a task,
  drafts steps with bounded parallel workers (default 1, max 3 via
  `ASH_ORCHESTRATOR_WORKERS`), optionally gates each proposal through the
  reviewer agent (`ASH_ORCHESTRATOR_REVIEW=1`) and queues every passing
  proposal for human approval. Nothing is executed or auto-approved.
  New CLI: `python dev.py orchestrate "task" [--steps N] [--workers N]
  [--review] [--provider P]`.
- Context compaction: `core/compaction.py` targets a token budget for the
  assembled history (`ASH_CONTEXT_BUDGET`, default 2000 tokens). Newest
  exchanges stay verbatim (the single newest exchange is never split, so it
  can exceed the budget alone), older ones become a short deterministic
  summary (fully offline, no model call). The summary is injected as
  reference data, not instructions, and the trace reports dropped exchanges
  and before/after token estimates. A malformed `ASH_CONTEXT_BUDGET` falls
  back to the default instead of crashing chat.
- Approval state: decisions are serialized with a file lock, so concurrent
  web/CLI decisions cannot lose an update.
- Web interface: refuses non-loopback binds; `/api/status` degrades to an
  error field on corrupt runtime state instead of taking the UI offline.
- Providers: the Gemini model name and key are URL-encoded in the request
  URL, so custom model ids with spaces or slashes cannot corrupt the path.
- Memory portability: `/memory export [path]` and `/memory import <path>` with
  full profile validation; export round-trips exactly.
- Contextual understanding: expanded follow-up discourse patterns, elliptical
  questions ("which one?", "why?"), and keyword overlap against the
  assistant's last reply, not only the previous user message.
- History selection: selected exchanges are restored to chronological order
  and trimmed as whole exchanges, so history never starts with an orphan
  assistant reply or splits a user turn from its answer.
- Web interface security: loopback-only Host allowlist (DNS-rebinding
  protection), same-origin Origin check and required JSON content type on
  POST, strict Content-Security-Policy with the inline script moved to
  `/app.js`, `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`.
- Tests: 337 passed (unclosed-DB ResourceWarnings pending cleanup).

## 0.9.0 Liquid Glass — 2026-12-11

- Added `ash_ui/`: a zero-dependency, loopback-only HTTP interface.
- Added `ash.py ui [--host] [--port]` to launch it at `http://127.0.0.1:8765`.
- Self-contained glass UI with animated aurora, frosted panels, chat, provider/memory panel, light/dark glass.
- Endpoints: `/api/status`, `/api/chat`, `/api/memory`, `GET /`.
- Version bumped to 0.9.0 in `core` and `pyproject.toml`.
- Beta polish: Thought Trace, Memory Garden, Provider Pulse and a "why ASH" strip.
- Installable PWA: manifest, service worker, offline shell and generated icons.
- Tests: 215 passed, 1 known warning; live PWA HTTP smoke test passed.

## 0.4.0 foundation — 2026-12-11

### Reliability
- Worker lifecycle states with explicit transitions, reaper-confirmed thread release, shutdown sessions and overall deadlines.
- Owner identity using nonce plus Linux process start time; PID reuse is detected via `/proc`.
- CAS orphan recovery with durable recovery intent, exact task/job linkage and idempotent finalization.
- Task state file locking, atomic claim, heartbeat, stale-task recovery and desired-vs-actual divergence reports.
- Provider failure contracts, transient-only cooldowns, retry without final-attempt sleeps, and hardened JSON extraction.

### User control
- Opt-in memory with admission policy, provenance and explicit promotion of internal evidence.
- `/memory on|off|add|list|update|delete|promote`.
- Approved proposals are syntax-checked, backed up and applied only by explicit command.

### Developer experience
- `dev.py run|status|jobs|providers|state|apply|recover|demo`.
- `ash chat|demo|status|memory|version` friendly CLI.
- `python dev.py demo` — offline presentation walkthrough using temporary state.
- `state --json` exposes jobs, tasks, workers, providers and divergences.
- Per-test runtime-state isolation; real state files are never mutated by tests.

### Documentation
- `README.md`, `docs/ARCHITECTURE.md`, `docs/SECURITY.md`, `docs/DEMO.md`.

### Tests
- 205 passed, 1 known warning (intentional SystemExit thread-exception test).

### Known limitations
- Offline LLM operation requires a local Ollama-compatible server.
- Voice uses Termux commands, not native Android speech APIs.
- No native Android UI or structured context compaction yet.
