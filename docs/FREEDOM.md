# ASH Freedom Engine

The Freedom Engine separates **style** from **safety**:

- `core/personality.py` — user-controlled conversation style.
- `core/content_policy.py` — immutable, auditable conversation policy.
- `automation/safety.py` — filesystem/proposal safety (unchanged).
- `providers/capabilities.py` — honest provider capability registry.
- `providers/images.py` — OpenAI Images adapter using the existing
  `requests` dependency.

Personality settings never weaken provider restrictions or safety rules.

## Personality modes

| Mode | Behaviour |
|---|---|
| `casual` | Natural, friendly, occasional emojis; the original baseline personality is retained. |
| `professional` | Precise, respectful, structured, no emojis by default. |
| `direct` | Concise, answer-first, no filler or small talk. |
| `custom` | Follows the user's bounded custom instructions. |

`profanity_permitted` affects **style only**. Ordinary profanity is never
treated as inherently harmful. A request can still be declined for real-world
harm, and the refusal must be explained plainly.

Configure through the **Personality** panel in the UI or:

```sh
curl -X POST http://127.0.0.1:8765/api/personality \
  -H 'Content-Type: application/json' \
  -d '{"mode":"direct","tone":"concise","profanity_permitted":false,"custom_instructions":""}'
```

`config/personality.json` is gitignored. If missing or invalid, ASH falls back
to the existing `config/identity.json` personality.

## Conversation policy

`core/content_policy.py` instructs ASH to:

- engage respectfully with sensitive but appropriate topics;
- distinguish educational/creative context from real-world harm;
- explain refusals clearly and offer safe alternatives;
- never classify ordinary profanity as harm;
- never claim unsupported provider capabilities or bypass restrictions.

`LAST_CONTEXT` exposes non-sensitive flags (`personality_mode`,
`profanity_permitted`, `educational_context`, `profanity_detected`,
`policy_version`) in the UI trace. Message text is never stored there.

## Image generation

ASH advertises image generation **only** for providers with a real adapter.
`get_post /api/capabilities` reports capability and key status; today only
OpenAI Images is listed, with `image_generation: true` and `cost: paid`.

Setup for TEST:

```sh
# in .env (gitignored, mode 600)
OPENAI_API_KEY=sk-...
# optional: OPENAI_IMAGE_MODEL=gpt-image-1
```

Then use the **Image studio** panel or:

```sh
curl -X POST http://127.0.0.1:8765/api/images/generate \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"a cinematic bat over midnight blue glass","size":"1024x1024"}'
```

Generated images are saved under `generated/` (gitignored) and served from
`/generated/<name>`. ASH never sends images to third parties after generation.
All provider content rules remain in force; ASH does not bypass them.

## Verification

`python -m pytest -q` → 337 tests (all image tests mocked; no paid calls).
`bash scripts/launch_check.sh` → PASS.

After adding a real `OPENAI_API_KEY`, one small paid test may be run with
explicit user approval:

```sh
python -m pytest tests/test_images.py -q   # still mocked; no spend
```

## Rollback

Delete `config/personality.json`, `core/personality.py`,
`core/content_policy.py`, `providers/capabilities.py`, `providers/images.py`,
`docs/FREEDOM.md` and their tests; revert `core/assistant.py`, `ash_ui/*`,
`.gitignore`, `README.md`, `CHANGELOG.md` and `docs/API.md`. No existing
safety file is modified.
