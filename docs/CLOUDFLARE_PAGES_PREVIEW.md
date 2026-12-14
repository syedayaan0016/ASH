# ASH Cloudflare Pages Preview (Option A — static UI shell only)

Status: **preview-only / no production deploy without explicit approval**.

## What this is
- A **static UI-shell preview** of `frontend/` hosted on Cloudflare Pages (free tier).
- Intended for visual/UX inspection only.

## What this is NOT
- Not a working ASH instance.
- No local Python backend, no `/api/*`, no live chat/memory/tasks/images/payments/export/status.
- Not a private/local ASH session and not a data-processing deployment.
- No custom domain, no analytics, no secrets, no API proxy.

## Required guards (must remain true)
- Banner states: static preview, backend unavailable, features/data not active.
- Preview mode is detected when ASH token is not injected (`__ASH_TOKEN__` / missing) or host is not loopback.
- Backend actions are disabled/fail clearly in preview mode.
- Service worker is **not** registered in preview mode (avoids stale “functional app” cache illusion).
- `__ASH_TOKEN__` placeholder stays placeholder; never embed real tokens/keys.
- Publish only `frontend/` assets. Do **not** publish `ash_ui/`, `core/`, `memory/`, `.env`, scripts, tests, or backend code.
- No secrets/env vars in Cloudflare Pages project.

## Cloudflare Pages config (manual dashboard, no production connect without approval)
- Project type: static assets (no build).
- Framework preset: None.
- Build command: *(empty)*
- Build output directory: `frontend`
- Root directory: `/` (repo root)
- Environment variables: **none**
- Branch: use a preview/non-production branch for preview deploys. **Do not deploy production branch without explicit approval.**

## Pre-publish verification
1. Open preview URL in a fresh/private browser profile.
2. Confirm banner is visible on load.
3. Confirm no `/api/*` requests succeed and no backend actions work (chat/send/memory/tasks/images/payments/export/refresh).
4. Confirm browser DevTools: no service worker registered for preview host.
5. Confirm no secrets/tokens/keys in deployed files (search bundle for `sk-`, `AIza`, `GEMINI_`, `OPENAI_`, `RAZORPAY_`, real tokens).
6. Confirm only `frontend/` files are published.

## Rollback / recovery
- Cloudflare dashboard: disable/delete the Pages project, or detach the branch, or roll back to previous deployment.
- Git: revert the preview-mode commit (normal revert; no destructive history rewrite).
- Local app: unaffected (local Python backend + loopback remains the source of truth).

## Security notes
- Static preview exposes only public UI files; acceptable only with the guards above.
- Do **not** implement Option B (hosted API split) without separate security design + SAGE review.
- Any real provider/payment keys remain server-side on local ASH installs only.
