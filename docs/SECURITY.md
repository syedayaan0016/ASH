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

## Image generation and history

- Generation is performed by an explicitly selected adapter; provider cost,
  setup state and prompt-sharing limitations are shown before the request.
- Generation and history writes require the per-server session token, same-origin
  JSON, bounded request bodies, validated prompt/size values and a rate limit.
  The client requires a separate consent checkbox for every generation.
- Provider keys stay on the backend. Only the prompt is sent to the selected
  provider after consent; generated image bytes are never uploaded by ASH.
  Provider errors are sanitized.
- Image history uses parameterized SQLite queries in
  `automation/state/images.db`; only prompt and generation metadata are stored,
  and the database file is mode `0600`. It is local plaintext, not encrypted.
  The generated image stays under `generated/` and is served only by a
  validated basename.
- History responses require the session token and reject malformed stored
  filenames. Deletion requires a second explicit UI action and is scoped to one
  row/file. There is no password-based user login, so ASH stores no passwords.

## Hybrid AI providers

- Provider keys are backend environment values only. The registry exposes auth
  *type*, never the variable value; status payloads and the PWA contain no
  credentials.
- Provider errors pass through secret redaction before logging or returning to
  the client. URL query keys, bearer tokens, `x-api-key` and common key formats
  are replaced with `[REDACTED]`.
- Cloud endpoints are fixed constants. Cloudflare account ids are validated
  against `[A-Za-z0-9_-]{1,64}` before being inserted into a URL.
- Local provider endpoints must be literal loopback addresses. URLs with
  credentials, query strings, fragments or remote hosts are rejected, which
  prevents SSRF and endpoint redirection.
- `ASH_LOCAL_ONLY=1` filters cloud providers before selection and fallback, so
  a failing provider cannot cause prompts or memory to leave the device.
  Explicit `--provider` selection is refused under local-only mode rather than
  bypassing the filter. Image generation is blocked because every image
  adapter is cloud-hosted.
- Free-only routing (`ASH_FREE_ONLY=1`) prevents paid provider selection for
  text chat and refuses the paid OpenAI image adapter. It does not inspect the
  model id inside a free provider, so a paid `OPENROUTER_MODEL` is an explicit
  user override. Quota limits that are unknown are never treated as unlimited.
- No account creation, identity rotation, shared/stolen keys or paid spending
  is performed by ASH. There is no automatic model download.
- Quota state is local plaintext (`automation/state/provider_quota.json`),
  written atomically with owner-only parent-directory expectations. It contains
  counters and timestamps, not prompts or credentials.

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
