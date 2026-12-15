# ASH daemon lifecycle P1 security plan

**Status:** Revised plan submitted for independent SAGE review. This document is a plan only; implementation remains blocked pending an explicit SAGE `PASS`.

## Scope and runtime assumptions

- Replace the detached UI daemon's bare-PID lifecycle with identity-bound state and authenticated loopback shutdown. Do not change unrelated UI/API security boundaries; originless GET/session boundaries remain P2 and out of scope.
- Keep the existing Python HTTP server architecture. Preserve foreground `ash.py ui` and `dev.py ui` behavior.
- Target Android/Termux Python 3.14.10. Device checks confirm `/proc/sys/kernel/random/boot_id` and `/proc/<pid>/stat` start ticks are readable. `os.pidfd_open` and `signal.pidfd_send_signal` are unavailable. The design never signals a PID and does not depend on pidfd.
- Daemon mode must bind only a numeric IPv4/IPv6 loopback address. If configured runtime storage lacks the required POSIX ownership, mode, no-follow, atomic-rename, fsync, or flock behavior, fail closed. Do not chmod existing paths or unrelated files.

## 1. Runtime state and locking

- Keep state in one `server.state.json` file under `ASH_RUNTIME_DIR` (default `~/.ash`). It contains a schema version, random instance ID, lifecycle state, actual numeric loopback bind address and port, high-entropy per-instance control token, and parent/child process identity records.
- Create a new runtime directory with mode `0700`. For an existing directory, inspect without following symlinks and require a directory owned by the current effective UID with owner-only permissions. Unsafe or unverifiable paths fail closed and remain untouched.
- Create/validate `server.lock` without following symlinks. Open with `O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW` (and exclusive creation where appropriate), mode `0600`; `fstat` must show a regular file, current effective UID, link count one, and no group/other permissions. Fail closed on any mismatch. Use persistent `fcntl.flock`; never unlink the lockfile.
- Validate an existing state file without following symlinks; require a regular file, current effective UID, and mode `0600`. Never repair unsafe existing permissions automatically.
- Serialize all lifecycle decisions and state cleanup under the lock. Write state through a unique same-directory temporary file opened exclusively and without following symlinks, with mode `0600`; write the complete JSON, fsync the file, atomically replace the state file, then fsync the containing directory. Re-read and compare the exact instance/state before every conditional update or deletion.
- Generate the instance ID and control token using a cryptographically secure standard-library generator. The token exists only in the private state file and the matching server process's memory. Never put it in argv, environment, URL, request body, HTML, logs, or error output. Do not rotate a token while its instance may still be alive; a new token is created only for a new instance after prior state is proven stale/removed.

## 2. Process identity

- Record boot ID, PID, `/proc/<pid>/stat` start ticks, and expected full script/command identity for parent and child. Include the nonsecret instance ID in the child command line to support recovery scans.
- Parse `/proc/<pid>/stat` after the final `)` in `comm`; do not split the complete line naïvely. Inspect its process state as well as start ticks.
- A boot-ID or start-tick mismatch, confirmed absent process, or matching-identity zombie/dead state (`Z`/`X`) proves the recorded process is no longer executing. For `Z`/`X`, require boot ID and start ticks to match the recorded identity; an empty command line alone proves nothing.
- A command-identity mismatch by itself is `unknown`, not proof of exit. Permission errors, unreadable proc data, malformed records, or incomplete process enumeration are also unknown. Retain the state and block duplicate starts in unknown cases.
- Never use `os.kill`, numeric PID signals, or a pidfd fallback.

## 3. Start, reservation, and child claim

1. Under the lock, validate existing state. If a valid matching instance is starting, child-starting, running, or stopping, do not launch another daemon. Return the appropriate starting/running/stopping/unknown status. Clean stale state only after proof and a locked reread.
2. For a new instance, atomically write a `starting` reservation containing instance ID, token, parent identity, and intended loopback bind before spawning.
3. Spawn the child with only a nonsecret `--instance-id` argument (plus normal nonsecret daemon arguments). The child must find and validate the exact reservation.
4. After `Popen`, the parent may add the observed child identity only while holding the lock and only if a fresh reread still shows that exact instance in the expected `starting` state. It must not overwrite `child-starting`, `running`, or `stopping` state. Parent/child updates are compare-and-swap transitions.
5. Before creating/binding the HTTP listening socket, the child acquires the lock, validates the exact reservation and its own boot/PID/start-tick/command/instance identity, then atomically claims it as `child-starting`. If the claim fails, it must not bind.
6. Bind only the numeric loopback address recorded for this instance. Do not serve requests until bind succeeds and the child has atomically changed its exact `child-starting` record to `running`. If bind or the state update fails, close any socket and conditionally clean only the unchanged matching instance record.
7. If the parent dies between spawn and recording the child PID, the child may claim the matching reservation. For an abandoned parent-only reservation, cleanup requires the exact parent identity to be proven absent and a complete `/proc` scan to find no process command line carrying the instance ID. Any unreadable/incomplete scan or ambiguous state is retained; no duplicate is started.

## 4. Private daemon control and health routes

- Add daemon-only `POST /api/server/shutdown` and authenticated `GET /api/server/health`; neither is exposed through UI controls. Health returns only the instance ID and lifecycle state. Keep public `/api/status` unchanged.
- The server loads the token from the safe private state record for its exact instance once at startup and retains it in memory. Require the token in a dedicated `X-ASH-Server-Control` header with fixed format/length validation and `hmac.compare_digest`. Never accept the token from a URL or body. Do not log request headers or echo credentials.
- On the server, require the actual client peer address to be loopback. Require Host to be the exact bound numeric loopback authority or literal `localhost` on the exact bound port. Ignore forwarded headers. Reject `Origin: null` and any explicit Origin whose normalized authority does not match the request authority; do not enable CORS. An absent Origin is permitted for the CLI only when the header secret is valid.
- Protect a per-instance shutdown-scheduled flag with a lock. A first valid shutdown request sends the accepted response and flushes it before scheduling `server.shutdown()` on a separate helper thread. Same-instance retries may receive accepted status but must not schedule another shutdown thread.
- Health is authenticated and bound to the instance. The CLI accepts it only when process identity matches immediately before and after the direct request; process exit, identity uncertainty, or port reuse yields unknown, never running.

## 5. CLI stop, status, and request transport

- Use `http.client.HTTPConnection` directly to a numeric loopback literal selected from the verified bound address; the current server is HTTP, so no HTTPS/proxy path is needed. Do not use `urllib` or honor environment proxy configuration.
- Before transmitting the control header, validate the address with `ipaddress.ip_address(...).is_loopback`. After connecting and before sending credentials, inspect `conn.sock.getpeername()` and require a loopback peer and the exact expected port. If checks fail, close the connection without transmitting the token.
- Do not follow redirects. Treat every 3xx as failure, do not resend the header, preserve state, and report unknown/failed.
- Under the lock, stop verifies the exact record and process identity, then CAS-transitions it to `stopping`; release the lock before HTTP and bounded waiting. Repeated stops are permitted only for the same instance/token. A matching live stopping instance remains active; start never duplicates it.
- After an accepted shutdown request, wait only for the exact recorded instance to be proven exited using boot ID, start ticks, command identity, and `/proc` state. Reacquire the lock, reread state, and remove it only if the same instance remains recorded and exit is proven. A timeout, token/network error, permission failure, or unknown identity retains the stopping record for retry and reports unknown/failed. Never unlink state merely because HTTP returned accepted.
- Status/start require both matching local process identity and authenticated health from the same instance. A healthy endpoint alone is not proof of ASH identity. Unknown or unverifiable state is retained and blocks duplicate starts.

## 6. Failure cleanup and recovery

- Every cleanup runs under the lock, rereads state, and compares the exact instance and expected transition before mutation/deletion.
- Spawn failure may clean only the unchanged parent reservation when no child could have been created. If spawn outcome is ambiguous, retain state.
- A child that fails before bind may clean only its own unchanged `child-starting` record after establishing that bind was never established. If it exits after bind unexpectedly, cleanup requires the exact child identity to be absent/dead (`Z`/`X` with matching boot/start identity) and a complete process scan to find no matching instance. Uncertainty retains state.
- A reused PID is never signaled or contacted as a process. Boot/start mismatch identifies replacement; command mismatch alone remains unknown. HTTP control always requires the per-instance secret and identity/health checks.

## 7. Required focused tests

- Runtime directory/state/lock ownership, type, mode, symlink, hard-link, and unsupported-filesystem failures; no chmod or cleanup of unsafe existing paths.
- Atomic state writes, file and directory fsync, persistent lock behavior, and compare-and-swap protection against parent overwriting child state.
- Reservation and child-claim races; parent crash before spawn, after spawn and before PID write; child claims before bind; failed bind/update closes socket and cleans only exact state; incomplete `/proc` scans retain reservations; concurrent starts never duplicate.
- Boot-ID/start-tick mismatch, command mismatch alone, absent process, unreadable proc data, matching `Z`/`X`, empty command line, and PID reuse; no numeric `os.kill` calls and no pidfd requirement.
- Shutdown/health token missing, malformed, wrong, valid, URL/body token rejection, no credential logging, `Origin: null`, evil/mismatched Origin, nonloopback peer, incorrect Host/port, and CORS absence.
- `HTTP_PROXY`, `HTTPS_PROXY`, and `ALL_PROXY` set; proxy interception attempt; connected-peer verification before header transmission; external 302 response rejected with no second request or credential forwarding.
- Stop retry/idempotency and single shutdown scheduling; timeout retains `stopping`; valid stop waits for the exact process exit; cleanup never deletes a newer instance; unmanaged healthy port is not treated as ASH.
- Numeric IPv4/IPv6 loopback and literal `localhost` authority/origin behavior; originless CLI works. Existing foreground `ash.py ui` and `dev.py ui` behavior remains unchanged.

## Assumptions and unresolved risks

- The security boundary is against stale/reused PIDs, accidental concurrency, hostile web content, and other local processes with different UIDs. A compromised process running as the same UID can read the private state/token and is outside this design's protection.
- Android/Termux `/proc` visibility and filesystem semantics can vary by device and by configured `ASH_RUNTIME_DIR`. The implementation must detect unsupported or incomplete capabilities and fail closed. This can leave an unknown/stale record blocking daemon restarts until manual user recovery; availability is intentionally subordinate to not touching an unverified process.
- The token is sent over plain HTTP only to a verified loopback peer. No proxy or redirect is permitted. Other same-UID software can access the token by design under the stated threat model.
- The implementation must not broaden this P1 into the separately classified P2 originless GET/session work.
