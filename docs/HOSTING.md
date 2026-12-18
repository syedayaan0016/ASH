# ASH hosting evaluation (2026-12-18)

Status: **evaluation only — no migration performed or approved.**

ASH is a single-user, loopback-only, local-first app. The server refuses
non-loopback binds (`ash_ui/server.py:create_server`), serves a strict-CSP
same-origin UI with a per-server session token, stores state in local files
(JSON + stdlib SQLite), and ships an Android WebView that targets
`http://127.0.0.1:8765/` on the phone itself. Any hosted option below would
require a hosted-mode design (real authentication boundary, HTTPS, state
backup story) plus SAGE review and explicit owner approval — none of which
exists today.

## Options evaluated

### PocketBase — reject
- Not used anywhere in this repo. It would add a second runtime and a second
  SQLite store next to the working stdlib server, and its user-auth model
  conflicts with the per-server session token.
- Upstream risk: the PocketBase GitHub repository is archived and its
  maintainers indicate updates may move off GitHub. Poor long-term dependency.

### Oracle Cloud Always Free — not suitable without redesign
- Free ARM tier was reduced in 2026 to 2 OCPU / 12 GB (1,500 OCPU-hours +
  9,000 GB-hours/month), home region only, 10 TB/month egress.
- Idle instances can be reclaimed when CPU/network/memory stay below 20%
  for 7 days — exactly the profile of a sporadically used personal
  assistant. "Out of host capacity" errors are also documented.
- Loopback-only bind rejection blocks a drop-in deployment.

### Cloudflare Pages — static preview only (already documented)
- `docs/CLOUDFLARE_PAGES_PREVIEW.md` sanctions a static UI-shell preview:
  no backend, no `/api/*`, no custom domain, no analytics.
- Free tier limits (verify before use): 500 builds/month, 20,000 files,
  25 MiB per asset, 100 custom domains per project.
- The full app cannot run on Workers: `http.server`, `fcntl.flock`, daemon
  threads, local SQLite files, and Termux subprocesses are unavailable in
  isolates. A hosted API ("Option B") requires separate security design.

### Coolify — plausible future VPS option, not drop-in
- Self-hosted Coolify is free; Coolify Cloud starts around $5/month.
  Minimum server: 2 CPU / 2 GB RAM / 10 GB disk with Docker.
- This repo has no Dockerfile/compose file, and a proxied container must
  listen on `0.0.0.0`, which `create_server` hard-rejects today. Needs a
  hosted bind mode + auth + persistent volumes for SQLite state.

### Umami — reject
- ASH's UI and docs state "no analytics or tracking cookies". Adding Umami
  would contradict that stance and require relaxing the
  `script-src 'self'; connect-src 'self'` CSP — a security regression.

## Cost/limit honesty

Free tiers are not unlimited and can change or be reclaimed (Oracle idle
reclamation, Cloudflare build/request caps, PocketBase upstream archiving).
Re-verify current limits on each vendor's official pricing/limits page
before committing to any migration.

## Deployment today

- Local install: `pip install -r requirements.txt` then `python ash.py ui`.
- CI: `.github/workflows/test.yml` runs tests (`checks` job =
  `scripts/launch_check.sh` + `release_check.sh`) and an Android debug APK
  build. There is deliberately **no deploy/publish workflow**.
- Payment webhooks (optional Razorpay) need HTTPS reachability; see
  `docs/PAYMENTS.md` for the tunnel requirement.
