# ASH daemon lifecycle P1 — approved v2 plan

**Status:** SAGE accepted plan; implementation authorized by the user. This does not authorize commits, pushes, tags, or publication.

## Safety decisions

- Use one private `server.state.json` record for reservation, process identity, lifecycle state, instance ID and control token. No separate token file.
- Never signal a PID. Python on this device has no pidfd APIs; stop uses a dedicated authenticated loopback control route.
- Use only a numeric loopback bind and fixed non-zero port in daemon mode. Foreground UI retains existing port-0 test support.
- Keep unknown or unverifiable state; availability is secondary to not acting on a reused PID or untrusted runtime path.

## Runtime storage

- Resolve the absolute runtime path by anchoring at the verified private home directory (on this device `/` cannot be opened; the SAGE-accepted adjustment requires `realpath(HOME) == HOME`, a non-symlink directory, owner == euid and mode `0700`, and `lstat`/`fstat` identity match), then walking the lexical descendants with `O_DIRECTORY | O_NOFOLLOW` and directory-relative opens. Reject `.`/`..`, symlinked components, non-directories, or incomplete checks. The anchored dirfd is passed to the child; the child never re-resolves the runtime path.
- A newly created runtime directory uses mode `0700`. Existing runtime directories must be owned by the current effective UID and owner-only; do not chmod an existing unsafe path.
- Open persistent `server.lock` relative to the verified dirfd with `O_NOFOLLOW`, mode `0600`; verify regular file, owner, link count one and owner-only permissions before `flock`. Never unlink the lock.
- Open/read/write state relative to the verified dirfd. State and unique same-directory temp files use mode `0600`, `O_NOFOLLOW`, exclusive creation, owner/type/link-count checks, file fsync, atomic `renameat`, and directory fsync. Pass the already-open runtime dirfd to the child with `pass_fds`; child does not reopen the path.
- If required dirfd, no-follow, rename, fsync, flock, ownership, or mode checks are unavailable, fail closed.

## Instance and lifecycle

- State schema records instance ID, state, fixed numeric loopback address/port, high-entropy control token, parent identity and optional child identity. Identity includes boot ID, PID, `/proc` start ticks, full expected command and nonsecret instance ID.
- Parse `/proc/<pid>/stat` after the final `)`; inspect process state. Boot/start mismatch or confirmed absence proves prior identity gone. Matching boot/start with `Z`/`X` means exited. Command mismatch alone, unreadable `/proc`, or incomplete scans means unknown; preserve state.
- Start writes a `starting` reservation before spawn. The child validates and claims the exact reservation as `child-starting` under lock **before binding**. Only after successful bind does it CAS to `running`. Parent updates use compare-and-swap and never overwrite child-starting/running/stopping. Parent crash in the spawn/write gap is recovered only by matching instance ID; ambiguous reservations block duplicate starts.
- States include `starting`, `child-starting`, `running`, and `stopping`. Start/status never launch a duplicate for a live starting/stopping instance. Cleanup is lock-protected, rereads state and requires exact instance/identity match.

## Control route and transport

- Daemon-only `GET /api/server/health` and `POST /api/server/shutdown`; public `/api/status` is unchanged.
- A daemon child reads the token from the private state record once into memory. Control uses only `X-ASH-Server-Control`, fixed token format and constant-time compare. Token is never in HTML, argv, environment, URL, body, logs, or errors.
- Require loopback peer, expected Host and port, same-origin when Origin exists; reject `Origin: null`/mismatch; no CORS. Originless CLI calls require the control token. Do not trust forwarded headers.
- CLI uses `http.client` directly to a numeric loopback address; ignores proxy env, verifies the connected peer before sending the token, and rejects redirects without forwarding the header.
- Shutdown scheduling is guarded by a per-instance lock and occurs at most once after the accepted response. Same-instance retries are idempotent. CLI retains state on timeout/unknown; successful cleanup only after the same process is proven exited.

## Port policy and tests

- `--daemon`, `--status`, and `--stop` reject port `0`; foreground `ash.py ui --port 0` remains available for tests.
- Tests cover directory/file ownership, modes and symlinks; unsupported operations; atomic state and CAS; parent/child races; spawn/bind failures; PID reuse and zombie handling; no numeric signals; private route auth/peer/Host/Origin; proxy env and redirects; retries/timeouts; stale cleanup; loopback host variants; foreground and `dev.py ui` compatibility.
