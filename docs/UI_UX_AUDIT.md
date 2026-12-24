# ASH UI/UX Audit

Date: 2026-12-18. Method: independent read-only audit of the actual frontend
(`frontend/index.html`, `js/app.js`, `js/chat.js`, `js/api.js`, `css/*.css`,
`sw.js`, `manifest.json`) cross-checked against the routes implemented in
`ash_ui/server.py`, followed by targeted fixes.

## Screen map (one unified application)

| Screen | Content |
|---|---|
| Chat | message log, assistant orb, voice labels, live-session overlay, composer (voice, attachments, stop), copy/share bar |
| Memory | live search, command form, editable/promotable/deletable memory list |
| Agents | worker records from `/api/workers` |
| Tasks | task list + create pending task |
| Images | prompt, provider/size pickers, consent, preview, 48-item local history with reuse/delete |
| Automation | job history + proposals with source review and approve/reject |
| Settings | appearance/motion/volume/text size, memory limit, copy/share, clear conversation (confirmed), payment status, provider/infrastructure dashboard, personality, exports, privacy/terms |
| About & Privacy | about fields, privacy policy, terms, storage/retention, data controls, AI disclosure |

Navigation: desktop sidebar, mobile floating tab bar, "More" panel sheet.
Every endpoint the UI calls exists on the server (verified).

## Verified findings and dispositions

| Finding | Severity | Disposition |
|---|---|---|
| Conversation search only changed the counter: `.msg { display:flex }` overrode `[hidden]` | high (feature broken) | FIXED: `.msg[hidden] { display: none !important; }`; matches reply text only (not action labels), re-filters new messages, hides the typing row |
| New chat UI (markdown, actions, attachments, search, typing) had no CSS | high | FIXED: styles added in `components.css` |
| Settings showed payment key/webhook fields the API never returned (always "not configured") | medium | FIXED: presence booleans added to `/api/payments/config` (never key material) |
| "Agent progress" bar was a jobs/tasks ratio presented as progress | medium | FIXED: labelled as a workload split, not completion |
| Runtime `state_error` and divergences from `/api/status` were swallowed (corrupt state looked like zeros) | medium | FIXED: shown in the agent activity surface |
| No way to cancel an in-flight reply | medium | FIXED: Stop button aborts the request; abort is preserved as `AbortError` (shows "Reply stopped.", not a connection error) and offers Retry |
| Manual "Reduce motion" only affected `<body>`, not descendants | medium | FIXED: selector now reaches all descendants and pseudo-elements |
| No top safe-area inset on mobile | low | FIXED: `env(safe-area-inset-top)` added |
| Live mute label could be stale at session start | low | FIXED |
| `interrupted` orb state ignored taps forever | low | FIXED: tap resumes listening |
| Native voice result forced the orb to idle inside a live session | low | FIXED |
| Chat markdown lacked tables/blockquotes; no syntax highlighting | low | FIXED tables/blockquotes 2026-12-22 (safe DOM renderer, Node-executed tests); syntax highlighting still OPEN (cosmetic) |
| Mobile tab bar wrapped: 10 buttons in a fixed 8-column grid | medium | FIXED: horizontally scrollable flex strip with 44px minimum targets |
| Compact chat controls (message actions, attachment remove) below 44px on touch | medium | FIXED: mobile media query raises them to 44px |
| Soft keyboard could cover the composer in the Android shell | medium | FIXED: `windowSoftInputMode="adjustResize"` in the manifest |
| Attachment-only messages could not be sent; attached files could break their code fence; SVG previews were accepted | medium | FIXED: attachments alone send, fence length follows the content, raster-only previews, FileReader fallback |
| Image previews/attachments inside chat | medium | OPEN: the chat API accepts text only |
| Multi-conversation history list and resume | medium | OPEN: requires a conversation data-model change (owner gate) |
| Token streaming | high | OPEN: provider adapters are non-streaming (`"stream": False`); no progressive display is claimed |
| Agents screen shows no agent roster, permissions or per-agent progress | medium | OPEN (backend surface needed) |
| Long-conversation virtualization | low | MITIGATED: DOM capped at 200 messages, storage at 100; no virtualization |

## Mobile / performance notes (Snapdragon 732G, Adreno 618, 6 GB)

- Glass is layered but bounded: `lg-glass` blur(12px) on floating controls only,
  opaque surfaces for content, static gradients instead of animated auroras.
- Reduced motion is handled for the OS preference, the in-app switch (fixed) and
  the no-backdrop-filter fallback; the CSS animation budget is asserted by tests.
- Touch targets: global 44px minimum; the compact message actions are the
  smallest controls and should be reviewed on device.
- Keyboard handling uses `interactive-widget=resizes-content` and the Android
  shell now declares `adjustResize`; on-device frame rate is still UNVERIFIED.
- Frame rate on this hardware is UNVERIFIED: no profiler was run in this session.

## Accessibility baseline

Semantic landmarks, labelled icon buttons, `aria-live` status regions, focus
management for the More sheet, and `:focus-visible` outlines. Markdown links
open only `http(s)` URLs with `rel="noopener noreferrer"`; model output is
rendered as text nodes, never HTML.
