# ASH — Deployment & infrastructure (provider-independent + optional OCI)

Status: **implementation ready; no cloud resources are provisioned by default.**
ASH runs entirely loopback-only on the local device (`python ash.py ui`) and
never requires a cloud account, a paid API, or Oracle Cloud Infrastructure
(OCI). OCI is documented strictly as an **optional** hosting target.

--------------------------------------------------------------------------------
1. Deployment modes (choose one)
--------------------------------------------------------------------------------

### Mode A — Provider-independent local deployment (default, recommended)

No cloud account, no paid resource, no network dependency for core features.

    # 1. Install Python (>=3.10; tested on 3.14).
    # 2. Copy .env.example to .env and fill in ONLY the provider keys you use.
    cp .env.example .env
    # 3. Install runtime dependencies.
    pip install -r requirements.txt
    # 4. Start the loopback-only UI.
    python ash.py ui                 # http://127.0.0.1:8765

All state stays on the device (`memory/`, `automation/state/`). AI providers are
optional: with none configured, ASH reports an honest offline error instead of
fabricating replies. Enable a local model (Ollama / llama.cpp) for fully offline
inference.

### Mode B — Container (Docker, any host)

Build once, run anywhere (amd64 and arm64, including Snapdragon-class ARM64):

    docker buildx build --platform linux/amd64,linux/arm64 -t ash:latest .
    docker run --rm --network host --env-file .env ash:latest   # Linux

The container binds loopback only (`--host 127.0.0.1`) and runs as a non-root
user. Because the server listens on the container's loopback, published ports
(`-p`) cannot reach it; on Linux use `--network host` so the browser reaches
`http://127.0.0.1:8765/`. On non-Linux hosts, run ASH natively (Mode A). See
`Dockerfile` and `.dockerignore`.

### Mode C — OCI Oracle Cloud Always Free (optional, never mandatory)

OCI is one possible host for the backend. It is **not** required and ASH works
without it. OCI Always Free (verified against Oracle's public docs, 2026):

- Compute: VM.Standard.A1.Flex (Arm/Ampere) — 2 OCPUs + 12 GB total across the
  tenancy, **or** up to 2× VM.Standard.E2.1.Micro (AMD, 1/8 OCPU + 1 GB each).
- 1,500 OCPU-hours + 9,000 GB-hours/month (home region only).
- 200 GB Always Free block storage (boot volumes count toward this).
- 5 Always Free volume backups.
- Object Storage: 20 GB + 50,000 API requests/month (Always Free account).
- Vault: software encryption keys free; 150 Always Free secrets.
- One Always Free Flexible Load Balancer (10 Mbps).
- VCN, Bastion (time-limited SSH), Email Delivery (3,000 emails/month),
  Notifications (1M HTTPS + 1,000 email/month), Monitoring.

**Important caveats (verified):** idle Always Free compute instances can be
reclaimed if CPU < 20%, network < 20% and memory < 20% (A1) over 7 days — the
exact profile of a sporadically used personal assistant. "Out of host capacity"
errors can prevent creation in a region. ASH therefore never hard-depends on
OCI; local mode remains the default.

See the architecture diagram and free-tier checklist below.

--------------------------------------------------------------------------------
2. OCI architecture diagram (text)
--------------------------------------------------------------------------------

                    internet (optional HTTPS terminator)
                          |
                          v
                    [ OCI Load Balancer (10 Mbps, Always Free) ]
                          |
                          v
                 +----------------------+
                 |   OCI VCN (private)  |
                 |  +----------------+  |
                 |  | Bastion (SSH)  |  |  time-limited admin access only
                 |  +----------------+  |
                 |  +----------------+  |
                 |  | ASH backend    |  |  python ash.py ui --host 127.0.0.1
                 |  | (loopback only)|  |     + local SQLite + JSON state
                 |  +----------------+  |
                 |  | Object Store   |  |  optional off-site backups (20 GB)
                 |  +----------------+  |
                 +----------------------+
                          |
                          v
                    Local device (PWA / WebView)
                    http://127.0.0.1:8765  (loopback, session-token gated)

The ASH backend itself binds loopback inside the VCN; end users reach it
through the load balancer or an SSH tunnel via Bastion. **ASH never opens its
UI port to the public internet.**

--------------------------------------------------------------------------------
3. Infrastructure inventory
--------------------------------------------------------------------------------

| Component | Local (default) | OCI Always Free (optional) |
|-----------|-----------------|----------------------------|
| Backend host | your device (loopback) | A1.Flex ARM or E2.1.Micro AMD VM |
| State store | memory/ + automation/state/ (JSON + SQLite) | same, on VM block volume |
| Backups | scripts/backup_restore.sh (local tar) | Object Storage + volume backups |
| Secrets | .env (0600, local only) | OCI Vault (150 secrets free) |
| TLS / edge | none (loopback) | OCI Load Balancer or customer TLS term |
| Auth | per-server session token | same + Bastion for admin |
| AI providers | optional cloud keys / local Ollama | same (keys stay in .env, server-side) |

--------------------------------------------------------------------------------
4. Container (Docker) configuration
--------------------------------------------------------------------------------

See `Dockerfile` (multi-stage `python:3-slim`, builds on linux/amd64 and
linux/arm64 via `docker buildx build --platform ...`).

Runtime notes:
- The container runs as non-root user `ash`.
- It binds `127.0.0.1:8765` only; publish with `-p 127.0.0.1:8765:8765`.
- Credentials are injected at runtime via `--env-file .env` — `.env` is never
  copied into the image (see `.dockerignore`).
- Healthcheck polls `127.0.0.1:8765`.

Build and run:

    docker buildx build --platform linux/arm64 -t ash:latest .
    docker run --rm --name ash -p 127.0.0.1:8765:8765 \
        --env-file .env ash:latest

--------------------------------------------------------------------------------
5. Environment variable template
--------------------------------------------------------------------------------

See `.env.example` (committed, placeholders only). Real values go in `.env`
(never committed, gitignored, mode 0600). Keys relevant to deployment:

- `LLM_PROVIDER_PRIORITY` — provider order (policy, not blind sequence).
- `ASH_FREE_ONLY` / `ASH_ZERO_PAID_MODE` — paid-provider guard (see below).
- `ASH_LOCAL_ONLY` / `ASH_PREFER_LOCAL` — privacy routing.
- `ASH_OWNER_TOKEN` — required to start the separate Owner Portal
  (`owner_portal.server`, read-only, loopback only).
- Provider keys: `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`,
  `SAMBA_NOVA_API_KEY`, `CLOUDFLARE_WORKERS_AI_API_KEY` +
  `CLOUDFLARE_ACCOUNT_ID`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
  `PERPLEXITY_API_KEY`, `DEEPSEEK_API_KEY`.
- Local models: `OLLAMA_HOST`, `OLLAMA_MODEL`, `LLAMACPP_ENDPOINT`,
  `LLAMACPP_MODEL`.
- Zero-paid survival: `ASH_ZERO_PAID_MODE=1` drops paid providers entirely and
  reports an honest offline error when none is reachable.

--------------------------------------------------------------------------------
6. Deployment scripts
--------------------------------------------------------------------------------

| Script | Purpose |
|--------|---------|
| `ash.py ui` | Start the loopback-only UI server (dev / production local). |
| `ash.py status` | Show provider and state summary. |
| `scripts/launch_check.sh` | CI launch gate: compile, pytest, optional ruff/secret scan, package check, loopback smoke on port 8796. |
| `scripts/release_check.sh` | Version/tag identity check. |
| `scripts/backup_restore.sh` | Backup / restore / integrity check / self-test for `memory/` + `automation/state/` (stdlib tar, read-only, never touches `.env`). |
| `owner_portal/server.py` | Separate read-only Owner Portal (P0); requires `ASH_OWNER_TOKEN`. |

Example backup:

    ./scripts/backup_restore.sh backup /mnt/backups/ash-$(date +%F).tar
    ./scripts/backup_restore.sh check /mnt/backups/ash-$(date +%F).tar

Restore (never silently clobbers live state):

    ./scripts/backup_restore.sh restore /mnt/backups/ash-2026-12-18.tar ./ --force

--------------------------------------------------------------------------------
7. Rollback instructions
--------------------------------------------------------------------------------

ASH is stateless with respect to code: rolling back the application means
restoring the previous code revision and, if state changed, the previous state
tarball.

    # 1. Stop the running server.
    # 2. Restore code to the previous commit (git checkout <previous>).
    # 3. Restore state from the last known-good backup:
    ./scripts/backup_restore.sh restore /mnt/backups/ash-2026-12-17.tar ./ --force
    # 4. Restart: python ash.py ui

Because state files are JSON/SQLite with atomic replace and file locks, a
partial write cannot corrupt live state; the backup script verifies JSON
integrity before restore.

--------------------------------------------------------------------------------
8. Backup & restoration guide
--------------------------------------------------------------------------------

Use `scripts/backup_restore.sh`:

- `backup <archive>` — tars `memory/` and `automation/state/` (only what
  exists), then self-verifies the tar listing.
- `check <archive>` — verifies the archive is a valid tar, rejects credential-
  bearing members (`.env`, secrets, `payments/`), and validates every JSON
  member parses.
- `restore <archive> [target] [--force]` — extracts into `target` (default
  repo root). Refuses to overwrite existing live state unless `--force` or
  `ASH_BACKUP_CONFIRM=1` (and an interactive prompt on a TTY).
- `selftest` — backup → check → restore into a temp dir and compare file
  listings.

Never back up or restore `.env` or any credential file. Never migrate JSON
state to SQLite.

--------------------------------------------------------------------------------
9. Security checklist
--------------------------------------------------------------------------------

- [ ] Server binds loopback only (`127.0.0.1`/`localhost`/`::1`); never `0.0.0.0`.
- [ ] `.env` is mode 0600, gitignored, never committed or copied into images.
- [ ] Session token is per-server (256-bit), injected into the shell meta tag,
  stripped before service-worker caching.
- [ ] CSP `script-src 'self'`; no inline script; `X-Frame-Options: DENY`.
- [ ] All state files (`memory/`, `automation/state/`) are mode 0600 in 0700
  directories; symlink-safe atomic writes.
- [ ] Webhooks verified with HMAC before anything is recorded.
- [ ] No API keys, session tokens, or database passwords in frontend code,
  logs, or git.
- [ ] Payment webhooks use HMAC verification + server-side fetch + reconcile
  (never trust client-side success notifications).
- [ ] Owner Portal (P0) is loopback-only, token-gated, read-only, audit-logged.
- [ ] Dependencies: `requests` + `python-dotenv` only at runtime; no bundler,
  no framework, no icon font, no chart library.

--------------------------------------------------------------------------------
10. Monthly cost estimate (INR)
--------------------------------------------------------------------------------

| Mode | Estimate | Notes |
|------|----------|-------|
| Local-only (default) | ₹0 | No cloud, no paid API, runs on existing device. |
| OCI Always Free | ₹0 | Within the Always Free allowances above. Subject to idle reclamation and host-capacity limits — **not a guaranteed SLA**. |
| OCI beyond free tier | ~₹3,000–₹7,000/month | Approximate for a 2 OCPU / 8 GB VM in a standard region; region-dependent. |
| Paid AI API | variable | Only if you explicitly add a paid key; ASH never enables paid APIs by default. |

Free tiers can change or be reclaimed without notice (OCI reduced its Ampere A1
allowance from 4 to 2 OCPUs in June 2026 with no public announcement). Do not
assume any free service is unlimited or permanent.

--------------------------------------------------------------------------------
11. Free-tier eligibility checklist
--------------------------------------------------------------------------------

- [ ] Tenancy home region supports Always Free A1.Flex (not South Korea North).
- [ ] Total compute ≤ 2 OCPU + 12 GB across all Always Free instances.
- [ ] Boot volume ≤ 200 GB total block storage.
- [ ] ≤ 5 volume backups.
- [ ] Object Storage ≤ 20 GB + 50,000 API requests/month.
- [ ] Idle usage acceptable (reclamation risk if < 20% CPU/network/memory for 7 days).
- [ ] You accept that host-capacity errors can prevent instance creation.

If any item cannot be met, stay in Mode A (local-only) — ASH is fully
functional without OCI.

--------------------------------------------------------------------------------
12. Provider-independent commitment
--------------------------------------------------------------------------------

ASH never depends on one AI provider, one hosting company, or a paid
subscription to preserve core functionality:

- Conversation history, personal memory, tasks, jobs, approvals and generated
  images are all stored locally (JSON + SQLite) and exportable.
- AI providers are replaceable: the router (providers/llm.py) supports Gemini,
  Groq, Cloudflare Workers AI, OpenRouter, SambaNova, Ollama, llama.cpp and
  more, with failover, cooldown and quota accounting.
- Local models (Ollama / llama.cpp) provide a fully offline fallback.
- `ASH_ZERO_PAID_MODE=1` guarantees no paid provider is ever used.
- `ASH_LOCAL_ONLY=1` guarantees no cloud provider is ever called.
