# ASH Security Hardening

Date: 2026-12-18. Method: independent read-only security review of
`ash_ui/server.py`, `owner_portal/server.py`, `payments/`, `automation/`,
`core/security_audit.py`, `core/content_policy.py`, CI, Docker, `.env.example`
and `.gitignore`, followed by targeted fixes and regression tests.

Classification: VERIFIED / PARTIALLY VERIFIED / UNVERIFIED / FAILED.

## Confirmed strengths (no finding)

- Every `/api/*` route requires the per-server session token (the daemon
  health route uses a separate control token).
- No CORS `Access-Control-Allow-Origin` is ever emitted; CSP, `X-Frame-Options:
  DENY`, `no-referrer` and `nosniff` are set; errors are truncated/sanitized.
- Static serving is whitelisted; generated images use signed, expiring URLs;
  proposal paths are contained with symlink checks.
- Payment webhooks verify HMAC over raw bytes with replay windows; crediting is
  idempotent (unique event index, `BEGIN IMMEDIATE`) and reconciles amount and
  currency with the provider.
- No committed secrets: `git grep` secret patterns over tracked files found
  only docs/test fixtures; `.env` is ignored and never tracked.
- Model output has no tool/subprocess surface: proposals require explicit
  review before application.

## Findings, fixes and evidence

| # | Severity | Finding | Disposition | Evidence |
|---|---|---|---|---|
| F1 | medium | `Dockerfile` used `COPY --chown=ash:ash` before `useradd ash`, so the image build should fail | FIXED: user is created before the copy | Docker build (CI job) |
| F2 | medium | `mock` webhook secret defaulted to `"mock-secret"`; anyone reaching the webhook port could forge signed events into the ledger | FIXED: no default secret; the mock provider fails closed unless `ASH_MOCK_WEBHOOK_SECRET` is set | `tests/test_payments.py::test_mock_webhook_requires_configured_secret` |
| F3 | medium | Owner Portal `/login` had no throttling; a weak owner token was brute-forceable | FIXED: 5 failures per peer per 5 minutes → HTTP 429, audited | `tests/test_owner_portal.py::test_login_is_rate_limited_after_repeated_failures` |
| F4 | low | Owner Portal POST had no Origin check (DNS-rebinding/CSRF hardening weaker) | FIXED: cross-site Origin rejected; same-origin HTTPS tunnels accepted (scheme-aware port comparison); Host allowlist intentionally not enforced because the portal is documented for owner tunnels | `test_cross_site_post_is_rejected`, `test_https_tunnel_origin_is_accepted` |
| F5 | low | Webhook server crashed on a non-numeric `Content-Length` | FIXED: parsed defensively, returns 400 | code review |
| F6 | low | Razorpay `payment_id` was interpolated into an API URL without validation (path shaping with merchant credentials) | FIXED: `pay_` id format enforced before any request | `tests/test_razorpay.py::test_fetch_payment_rejects_path_shaped_id` |
| F7 | low | `.dockerignore` only excluded `.env`/`.env.*.local`, so other env variants, `build/` and logs could enter the image | FIXED: `.env.*` (except `.env.example`), `build/`, `automation/logs/`, `automation/proposals/` excluded | Docker build + review |
| F8 | low | CI workflow had no `permissions:` block and uses tag-pinned actions | PARTIALLY FIXED: `permissions: contents: read` added; SHA pinning of third-party actions remains (needs a network fetch of the SHAs) | workflow diff |
| F9 | low | `launch_check.sh` used a predictable shared temp directory | FIXED: `mktemp -d`; the later cleanup trap now also removes the temp dir (it previously overrode the first trap) | `bash scripts/launch_check.sh` |
| F10 | low | `/api/payments/retry` assumed a Razorpay session; with another provider it raised a 500 | FIXED: both the active provider and the order's provider must be Razorpay; config `ValueError` handled | `tests/test_payment_ui.py` |

## Verification run

- Targeted security suites: `test_ash_ui`, `test_owner_portal`,
  `test_razorpay`, `test_razorpay_webhook`, `test_payment_ui`, `test_payments`,
  `test_security_audit`, `test_safety`, `test_approval`,
  `test_workforce_orchestration` → all pass after the fixes.
- Full gate: `bash scripts/launch_check.sh` → PASS (617 passed, 3 skipped;
  lint clean; packaging OK; UI smoke 200).

## SAGE re-review (independent, 2026-12-18)

Verdict: **APPROVE WITH CONDITIONS**. Conditions: fix the HTTPS-tunnel Origin
comparison, the launch-check EXIT-trap override, and byte-based attachment
accounting. All three are fixed, plus the recommended items (copy-failure
feedback, search matching only reply text, interrupted/muted orb edges,
non-persisted attachment notices, abort errors preserved as `AbortError`).
SAGE also confirmed no security regression in the fixes and rated the
markdown renderer safe (DOM text only, `http(s)`-only links).

## Remaining risk / owner-gated

- Hosted/public deployment remains REJECT until hosted-mode authentication and
  operator identity are owner-decided (the app is designed loopback-only).
- The session token is embedded in the served shell, so any local process that
  can read it can act as the user; closing that needs an OS/login boundary.
- CI action SHA pinning (F8) and a real Docker build on this device were not
  possible here (no Docker on the phone); CI covers the Docker job.
- Owner Portal token strength is the owner's responsibility (minimum length is
  enforced at startup, not entropy).
