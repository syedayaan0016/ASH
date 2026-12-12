# ASH security and privacy model

## Principles

- Least privilege: ASH needs no root, no bootloader unlock and no system-level access.
- Explicit permission: memory is opt-in; proposals require approval before application.
- User control: memories can be listed, updated, deleted and promoted by the user.
- No silent destruction: applying a proposal copies the existing target to a timestamped `.bak` first.
- No secret leakage: API keys live in the environment/`.env` (gitignored); error messages are sanitized.

## Memory

- `memory/profile.json` is private and gitignored.
- `add_memory()` requires meaningful content, rejects duplicates and records `source`, `scope`, `promoted` and `created_at`.
- User-sourced memories are injectable by default. Internal/derived memories are stored but **not** injected until `promote_memory()` is called.
- `/memory on|off|add|list|update|delete|promote` gives the user direct control.

## Proposals and code application

1. Generated code is written only under `automation/proposals/`.
2. `decide_proposal()` records `approved` or `rejected` only after a syntax check for approval.
3. `apply_approved_proposal()` requires an approved, syntax-checked record; validates that the target is inside the project, outside the proposals directory and free of symlinks; copies the existing target to `.bak`; then atomically replaces it.
4. No generated code is executed by the approval flow.

## Worker and recovery safety

- A job's owner identity is a nonce plus Linux process start time, not a bare PID.
- `same_process` without a live registry claim is classified `unknown`, never auto-recovered.
- `recover_orphaned_job()` refuses live owners and refuses unknown ownership unless explicitly allowed.
- Task mutation requires exact `active_job_id` and `active_owner_nonce` linkage and an `in_progress` task.
- Recovery is idempotent via a durable `recovery_id` and CAS finalization.
- Shutdown uses one overall deadline and never joins under a lock.

## Provider handling

- Provider errors are typed as `configuration`, `rate_limit`, `transient` or `invalid_response`.
- Only transient/rate-limit failures place a provider in cooldown; permanent 4xx errors stay immediately eligible for diagnosis.
- `_request_with_retry()` does not sleep after its final attempt.
- Error text is sanitized; raw keys are never logged.

## Local web interface

- Binds loopback only (`127.0.0.1`, `localhost`, `::1`).
- Rejects requests whose `Host` header is not a loopback name, which blocks DNS-rebinding attacks from web pages.
- `POST` requires `Content-Type: application/json` and a same-origin (or absent) `Origin` header.
- Served with a strict Content-Security-Policy (`script-src 'self'`, no inline script), `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `nosniff` and `no-store`.
- There is no login token: any other local app on the device can still call loopback. The checks protect against web content and rebinding, not against other local software.

## Payments (optional)

See [`docs/PAYMENTS.md`](PAYMENTS.md). Summary:

- Hosted checkout only: ASH never sees or stores card numbers (no PCI
  cardholder-data scope).
- Provider secrets live in `.env` only and are never logged or returned.
- Webhooks require valid HMAC signatures (Stripe with a 5-minute replay
  window, Razorpay over the raw body) and are recorded idempotently.
- The ledger stores routing metadata only, never payloads or customer data.
- Test keys are enforced unless `ASH_PAYMENTS_LIVE=1` and a live key is set.
- The webhook receiver binds loopback and needs an HTTPS tunnel in front.

## Known limits

- There is no OS sandbox. Treat generated proposals as untrusted until reviewed.
- SharedPreferences-style state files are plain JSON with POSIX locks; they are local-only and not encrypted.
- Licensed under Apache-2.0 (see `LICENSE`).
