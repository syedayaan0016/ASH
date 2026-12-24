# ASH Master Execution Plan

Target: public-user launch readiness by **30 December 2026**.
Owner: TITAN (autonomous execution) with SAGE as the independent quality gate.
Last updated: 2026-12-22.

## 1. Verified baseline (evidence, not claims)

| Item | Evidence |
|---|---|
| Branch | `milestone/0.3.4-security-reliability` |
| Tree before this session | clean except untracked `docs/SAGE_AUDIT_PACKAGE.md` |
| Last CI-green commit | `d8c6f14` (run 50295046665: tests 3.10/3.12/3.14, launch gate, Docker, Android APK) |
| Full test suite | `python -m pytest -q` → **830 passed, 3 skipped** (opt-in live provider tests; 2026-12-22) |
| Runtime dependencies | `requests`, `python-dotenv` only |
| Product shape | local-first, loopback-only Python PWA + Android WebView wrapper |
| Independent audit verdict | local-first release APPROVE WITH CONDITIONS; hosted/public deployment REJECT until hosted mode and operator identity are owner-decided |

CI green is necessary but not sufficient: it is not a reliability or security claim.

## 2. What ASH already is

- **Personal understanding**: memory (`core/memory.py`), context/relevance/compaction
  (`core/context.py`, `core/relevance.py`, `core/compaction.py`), personality.
- **Digital agency**: agents/workforce + approval + safety (`automation/`), proposal
  review tokens, tasks/jobs/workers.
- **Collective intelligence**: provider router with quota, capabilities, health,
  fallback and local-AI support (`providers/`).
- **One interface**: Liquid Glass shell (chat, memory, agents, tasks, images,
  automation, settings, about) served by `ash_ui/server.py`, token-gated.
- **Owner surfaces**: read-only Owner Portal (`owner_portal/`) and optional
  Razorpay payments.

## 3. Launch-critical workstreams

Status legend: DONE = implemented and verified this session; PARTIAL = implemented,
some acceptance criteria missing; OPEN = not started.

### A. Unified UI/UX (highest priority)
- DONE: one Liquid Glass design system across screens (`frontend/css/`).
- DONE: unified navigation (desktop sidebar + mobile floating tab bar + panel sheet).
- DONE (this session): chat intelligence layer:
  - safe markdown rendering (headings, lists, inline code, links, code blocks with copy);
  - per-message Copy actions, Regenerate on the latest reply, Retry on failures;
  - typing/loading state, error bubble with retry;
  - in-conversation search with match counter;
  - text-file attachments (capped 8 KB/file, 12 KB total, below the 16 KB server limit);
  - read-only "Intelligence & infrastructure" dashboard in Settings backed by
    `/api/infra/status` and `/api/capabilities`.
- PARTIAL: streaming token output (provider layer calls are non-streaming today:
  `providers/llm.py` sends `"stream": False`). Progressive display is not claimed.
- DONE (this session, owner-approved): multi-conversation history
  (`core/conversation_store.py`, `/api/conversations*`, history panel with
  open/new/rename/delete). The assistant keeps its 30-message working context;
  switching conversations rewrites that context.
- OPEN: image attachments in chat (server accepts text messages only).

### B. Security hardening
- Existing: per-server session token on every `/api/*` route, loopback binding,
  CSP, nosniff/frame-deny/referrer headers, signed expiring image URLs, rate limits,
  payment webhook verification, approval tokens for proposals.
- This session: independent read-only security audit of `ash_ui/server.py`,
  `owner_portal/server.py`, `payments/`, `automation/`, CI/Docker/secrets.
  Findings and dispositions are in `docs/SECURITY_HARDENING.md`.
- Open owner gates: hosted-mode authentication model and operator identity.

### C. Core functionality
- DONE: provider routing/fallback/quota/health, local-AI fallback, zero-paid mode.
- DONE: memory controls (search, edit, promote, delete, enable/disable, export).
- DONE: image studio (providers, sizes, consent, history, delete, reuse).
- DONE: agents/proposals with explicit approval before applying changes.
- PARTIAL: payment flows are optional and owner-configured; live-mode verification
  requires owner credentials (owner gate).

### D. Quality and release
- DONE: hermetic test suite, CI on three Python versions, Docker, Android APK.
- DONE (this session): tests for the new chat layer (`tests/test_chat_ux.py`),
  including a Node-executed parser test (skips when Node is absent).
- DONE: `bash scripts/launch_check.sh` (compile, tests, packaging, UI smoke).
- OPEN: SAGE final sign-off on the release candidate.

## 4. Execution order

1. Audit and baseline verification (done).
2. UI transformation and design-system convergence (in progress, see above).
3. Security hardening and regression tests.
4. Core functionality and disconnected-control fixes.
5. Release readiness: tests, docs, independent verification, owner gates.

## 5. Gates that pause execution (owner decisions, not silent guesses)

- Architecture or state-contract changes (e.g. multi-conversation storage, hosted mode).
- New dependencies, external services, credentials or spending.
- Destructive or hard-to-reverse actions.
- Commits, pushes, deploys or public-facing release actions.
- Genuine ambiguity where guessing would waste work.

Everything else continues autonomously through implementation, integration,
testing and verification.

## 6. Completion measure

Progress is measured in completed launch-critical requirements with evidence
(tests, reproduced commands, independent review), not in files changed or code
volume. A requirement counts as complete only when implemented, integrated and
verified; SAGE-discovered gaps count as remaining until independently verified.
