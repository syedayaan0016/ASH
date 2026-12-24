# ASH beta design system — Liquid Glass

## Identity

ASH is a calm, private assistant, not a novelty chatbot. The beta presents
three things immediately: it runs locally, memory belongs to the user, and
every reply has a visible trace. The interface never imitates another
assistant's branding.

## Principles

- **Local first** — the UI is served on `127.0.0.1` with no external assets.
- **Quiet luxury** — depth comes from translucency, light and spacing, not decoration.
- **Transparency** — Thought Trace shows what shaped a reply without exposing message text.
- **User control** — Memory Garden exposes provenance, promotion and deletion.
- **Honest status** — Provider Pulse shows availability and cooldown instead of hiding failures.

## Colour tokens

| Token | Dark glass | Light glass |
|---|---|---|
| Background | `#05060C` | `#F4F2F8` |
| Panel | `rgba(255,255,255,.07)` | `rgba(255,255,255,.55)` |
| Border | `rgba(255,255,255,.18)` | `rgba(30,30,60,.12)` |
| Text | `#EEF2FF` | `#191B26` |
| Accent | `#8AB4FF` | `#2E5AAC` |
| Accent 2 | `#C9A7FF` | `#6B4EA8` |

Three slow aurora blobs (blue, violet, rose) sit behind the frosted layer.

## Glass recipe

```css
background: var(--glass);
border: 1px solid var(--stroke);
border-radius: 28px;
backdrop-filter: blur(26px) saturate(160%);
box-shadow: 0 24px 70px rgba(0,0,0,.55);
```

## Typography and motion

- System UI stack; no web fonts or downloads.
- Headings use wide letter spacing for a technical, calm tone.
- Message bubbles rise 8px with a 280 ms ease; aurora drifts over 18 s.
- Status dots pulse gently; no flashing or rapid motion.

## Signature components

1. **Thought Trace** — input size, history count, personal memory, dynamic context, follow-up and voice flags. Counts and booleans only; never message text.
2. **Memory Garden** — each memory shows category, source, live/held state, plus Promote and Delete actions.
3. **Provider Pulse** — availability and cooldown remaining per provider, rendered as thin gradient bars.
4. **Why strip** — three differentiators visible above the conversation: local first, memory you own, traceable.

## Responsive behaviour

Desktop shows a 320px sidebar plus the conversation. Below 860px the sidebar
becomes a compact horizontal strip and secondary panels are hidden so the chat
stays usable on a phone.

## Anti-patterns

- No fake dashboards, no invented metrics, no cloud-required features.
- No exposing raw API keys or personal memory text in status surfaces.
- No heavy animation that slows the phone.

## 2026-12-13 — Liquid Glass material refinement

The original design system above remains the baseline. This refinement
replaces the generic frosted-glass treatment with a scoped Liquid Glass
material while keeping the same identity: local first, quiet luxury,
transparency, user control and honest status.

### Material scope

Liquid Glass is applied **only** to controls that float above content:

- the floating navigation pill (`.nav.lg-glass`);
- the central assistant control surface (`.orb-wrap.lg-glass`);
- the message composer/toolbar (`.composer.lg-glass`);
- contextual buttons and compact overlays.

Conversation bubbles, lists, memory items, settings and workspace cards use
opaque surfaces (`.glass`, `--surface`, `--surface-2`) so text stays readable.

### Visual language

- Deep black `#03050d` and midnight blue `#071026` backgrounds.
- Electric blue `#4fc3ff`, cyan `#67f0ff` and restrained violet `#a78bfa`.
- Thin specular inset highlight along the upper/left edge of glass.
- Very faint blue/violet edge tint instead of a rainbow outline.
- `backdrop-filter: blur(12px) saturate(155%) brightness(1.05)` on glass
  controls only — a CSS approximation of edge lensing, not a true shader.
- Static backdrop gradients replace the three animated `blur(90px)` auroras.

### Motion and fallbacks

- Moderate motion: transform/opacity on the orb, short control transitions,
  progress-bar width transitions.
- `prefers-reduced-motion: reduce` disables animations and transitions.
- `app.js` adds `lg-enhanced` or `lg-static` after checking
  `CSS.supports('backdrop-filter', ...)`; the static fallback uses opaque
  controls and no orb animation.
- Service-worker cache bumped to `ash-beta-shell-v8`.

### Verification and rollback

`python -m pytest -q` reports 532 tests; `bash scripts/launch_check.sh` is
PASS. Rollback: restore the `frontend/` tree (`index.html`, `css/`, `js/`,
`assets/`, `manifest.json`, `sw.js`) from Git and set the service worker
cache back to the previous `ash-beta-shell-*` name.

## 2026-12-13b — Mobile navigation and panel sheet

- Floating six-item tab bar below 860px with `env(safe-area-inset-bottom)`
  padding; the desktop sidebar nav is hidden there.
- The "More" tab opens the existing sidebar as a full-height panel sheet
  (`body.panels-open`) and exposes the complete screen navigation without
  duplicating controls; settings and automation remain reachable there.
- `interactive-widget=resizes-content` keeps the composer visible when the
  keyboard opens; screens animate in with a 180 ms transform/opacity and
  respect `prefers-reduced-motion`.

## 2026-12-18d — Chat intelligence layer

- Messages render safe markdown (headings, lists, inline code, `http(s)` links)
  as DOM text nodes; fenced code blocks get a Copy control. Model output is
  never assigned as HTML.
- Each message has a Copy action; the latest reply offers Regenerate and a
  failed turn offers Retry. A typing row covers the loading state and Stop
  aborts the in-flight request.
- The header search filters the conversation; text-file attachments appear as
  removable chips and are capped (8 KB per file, 12 KB total) below the 16 KB
  server request limit.
- Settings shows a read-only Intelligence & Infrastructure card (providers,
  privacy, cooldown, latency, requests today, local model, RAM budget) from
  `/api/infra/status` and `/api/capabilities`. The Agents screen shows the
  workforce roster with each role's tools (permissions) and context scope.

## 2026-12-13c — Image workspace and local history

- Images is a first-class desktop and mobile screen; mobile "More" retains
  access to the full navigation.
- The image form shows provider-specific sizes, limitations, and cost/quota
  labels. It requires a separate explicit consent check before sending a prompt.
- Recent generated images, local prompts, provider/model, size and timestamps
  appear in a responsive gallery. Prompt reuse is local; deletion is a
  two-step action.
- Image metadata uses the existing local-first Python server and SQLite
  (`automation/state/images.db`); no new dependency or hosted server is added.
