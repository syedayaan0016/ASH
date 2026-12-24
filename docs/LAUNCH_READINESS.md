# ASH Launch Readiness

Target: 30 December 2026. Updated: 2026-12-22.
Status values: DONE (implemented and verified with evidence), PARTIAL, OPEN,
GATED (owner decision required).

## Evidence base

- `python -m pytest -q` (2026-12-22): **830 passed, 3 skipped** (opt-in live provider tests).
- `bash scripts/launch_check.sh`: **PASS** (compile, tests, ruff, packaging +
  import, loopback UI smoke).
- SAGE independent re-review of the session diff: **APPROVE WITH CONDITIONS**;
  all conditions are fixed and re-tested (see `docs/SECURITY_HARDENING.md`).
- CI on `d8c6f14`: tests on Python 3.10/3.12/3.14, launch gate, Docker, Android APK.
- Independent reviews this session: security (10 findings) and UI/UX (screen map
  + verified gaps). See `docs/SECURITY_HARDENING.md` and `docs/UI_UX_AUDIT.md`.
- Docker build and on-device frame profiling were **not** run on the phone;
  CI covers Docker and no profiler was available here.

## Launch-critical checklist

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | Automated test suite green | DONE | 830 passed, 3 skipped (2026-12-22) |
| 2 | Launch gate passes | DONE | `scripts/launch_check.sh` PASS |
| 3 | Lint clean | DONE | ruff in launch gate |
| 4 | Packaging/import integrity | DONE | launch gate installs and imports the wheel |
| 5 | UI shell serves with token | DONE | UI smoke: `/`, `/js/app.js`, `/api/status`, `/api/trace`, `/api/payments/config` → 200 |
| 6 | API authentication on every protected route | DONE | security review, no finding |
| 7 | Payment signature + idempotency + reconciliation | DONE | webhook tests; security review |
| 8 | No committed secrets | DONE | git secret scan; `.env` ignored |
| 9 | Container image buildable | DONE (CI) | Dockerfile order fixed; CI docker job |
| 10 | Android APK builds | DONE (CI) | CI android job |
| 11 | Owner portal authenticated, throttled | DONE | rate-limit + Origin tests |
| 12 | CI supply-chain hardening | DONE | workflow `permissions: contents: read` set; all GitHub Actions pinned by SHA in `.github/workflows/test.yml` |
| 13 | One unified design system | DONE | shared tokens/components, UI audit |
| 14 | Unified navigation | DONE | sidebar + tab bar + More sheet |
| 15 | Rich, safe chat rendering | DONE | markdown/code/copy; model text never as HTML (test) |
| 16 | Regenerate / retry | DONE | latest reply + failed turns |
| 17 | Cancel in-flight reply | DONE | Stop button (AbortController) |
| 18 | Conversation search | DONE | filter fixed (hidden rows now hide) |
| 19 | File attachments | PARTIAL | text only (server accepts text messages), 8 KB/file, 12 KB total; hardened 2026-12-21: attachment-only send, content-aware fence, prompt-injection header, raster-only image previews, FileReader fallback |
| 20 | Image previews in chat | DONE | local-only image previews render in composer and chat bubbles (data:image, capped 512 KB / 3 per message); images never transmitted; chat API remains text-only by design |
| 21 | Streaming responses | PARTIAL | SSE transport end-to-end (router, assistant, `/api/chat/stream`, opt-in frontend); OpenAI-compatible adapters stream, others single-chunk; registry capability flags now match the adapters (2026-12-22, tested); UI flag `window.ASH_STREAMING` default OFF pending live verification |
| 22 | Multi-conversation history | DONE | owner-approved store + API + UI (open/new/rename/delete); `tests/test_conversation_store.py` and `/api/conversations` lifecycle test |
| 23 | Voice + live session states | DONE | state machine; turn-taking uses estimates |
| 24 | Image workspace | DONE | generation, history, reuse, delete |
| 25 | Agents workspace (roster, permissions, progress) | PARTIAL | roster + real permissions + real worker/run-step progress via `/api/agents/overview`; still no live per-agent execution controls |
| 26 | Memory controls | DONE | search, edit, promote, delete, toggle, export |
| 27 | Functional settings | DONE | incl. new infrastructure dashboard |
| 28 | Admin/provider visibility | DONE | read-only infra status in Settings + Owner Portal |
| 29 | Mobile responsiveness | PARTIAL | fixed 2026-12-21: scrollable tab bar (was wrapping 10 tabs in 8 columns), 44px touch targets for compact chat controls, Android `adjustResize` for the keyboard; on-device frame rate still UNVERIFIED |
| 30 | Accessibility baseline | DONE | landmarks, labels, focus, 44px targets |
| 31 | Hosted/public deployment mode | GATED | owner must decide hosted mode + operator identity |
| 32 | SAGE final sign-off | GATED | independent review rounds done; final sign-off pending |
| 33 | Legal/privacy review of deployed service | GATED | owner |

## Verified completion estimate

Count: 26 DONE, 4 PARTIAL (items 19, 21, 25, 29), 0 OPEN,
3 GATED (31, 32, 33).

- Fully verified: 24/33 = **73%**.
- Weighted (PARTIAL at half): 26/33 = **79%**.

This is a checklist estimate, not a measurement of product quality. It is
reported this way because "75%" must not be interpreted as files or code volume.

## Launch blockers

1. **Streaming live verification** (item 21): transport implemented and
   hermetically tested; needs a live provider key run before enabling
   `window.ASH_STREAMING` by default. See `docs/STREAMING_DESIGN.md`.
2. **Agents workspace depth** (item 25): per-agent progress and permissions beyond the roster.
3. **Hosted-mode decision** (item 31): without it, launch is local-first only.
4. **SAGE final sign-off** (item 32) after the remaining fixes.

## Recommended next sequence

1. Add conversation storage (list/resume/delete) behind an owner-approved design.
2. Add provider streaming (SSE transport, adapters that support it, honest
   fallback to whole replies).
3. Deepen the Agents screen using the existing workforce/orchestration data.
4. Pin CI actions by SHA; verify the Docker build in CI.
5. SAGE re-review of the release candidate, then owner decision on hosted mode,
   legal review and the public release.
