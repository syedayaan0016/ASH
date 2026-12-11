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
