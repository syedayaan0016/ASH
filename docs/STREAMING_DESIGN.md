# ASH Streaming Design

Status: implemented (router `chat_stream` + `StreamInterrupted`, assistant
`chat_stream`, `POST /api/chat/stream` SSE route, frontend client behind
`window.ASH_STREAMING`, default OFF). The OpenAI-compatible adapters
(OpenAI, DeepSeek, Groq, Perplexity, OpenRouter, SambaNova, Cloudflare
Workers AI, llama.cpp) implement `stream()` over SSE; the remaining
providers (Anthropic, Gemini, Ollama) render as a single whole-reply chunk
per rule 5 below. `/api/chat` remains the default, unchanged path.

Goal: show reply tokens as they arrive, without weakening ASH's fallback,
quota, privacy or honesty guarantees.

## Why this is not a one-line change

`ProviderRouter.chat()` (`providers/llm.py:1136`) walks eligible providers and
falls back on any failure. Streaming moves the failure boundary: a provider can
fail *after* some text was already shown. Silently restarting on another
provider would duplicate or contradict text the user already saw.

## Rules (contract)

1. **Fallback only before the first delta.** Until the first token arrives,
   behaviour is exactly today's: try the next eligible provider.
2. **No silent mid-stream switch.** After the first delta, a failure ends the
   stream with a typed error carrying the partial text. The UI keeps the
   partial reply, marks it interrupted, and offers Retry (which starts a fresh
   turn with a visible user action).
3. **Same eligibility.** Privacy, local-only, free/paid policy, capability,
   cooldown and quota checks apply per provider exactly as in `chat()`.
4. **Quota is recorded once per provider attempt**, including streamed ones.
5. **A provider without streaming support renders the whole reply as one
   chunk.** The UI must not label that as streamed.

## Adapter interface

Optional method on a provider:

```python
def stream(self, messages, model=None, temperature=..., max_tokens=...,
           timeout=...):
    """Yield text deltas. Raise ProviderError before yielding on failure."""
```

- OpenAI-compatible providers (OpenAI, Groq, OpenRouter, SambaNova, DeepSeek,
  Perplexity, llama.cpp): `stream: true`, parse `data:` SSE lines, stop at
  `[DONE]`.
- Ollama: NDJSON with `"stream": true`, read `message.content`.
- Gemini: `streamGenerateContent`; Cloudflare Workers AI and Anthropic: SSE.
- A provider without `stream` is wrapped as a single-chunk generator.

## Router

```python
def chat_stream(self, messages, ...) -> Iterator[str]
```

- Reuses `available()` + `_eligible()`.
- Buffers the first delta; on failure before it, records the failure and tries
  the next candidate (identical error text to today).
- After the first delta, raises `StreamInterrupted(partial, provider, error)`.
- `cancel_event` is checked between chunks (`_check_cancelled`).

## Assistant

`core/assistant.py` gets `chat_stream(question, ...)`:
builds the same context/history/personal-memory prompt as `chat()`, yields
deltas, accumulates the reply, and performs the existing
`save_memory(stored_messages)` and `LAST_CONTEXT` update exactly once at the
end (also on interruption, so partial replies are not lost).

## Server

- New route `POST /api/chat/stream`; `/api/chat` stays unchanged.
- Same session token, same-origin JSON checks and rate limit.
- Response: `Content-Type: text/event-stream`, `Cache-Control: no-store`,
  `X-Accel-Buffering: no`, chunked transfer, no compression.
- Events: `event: delta` / `data: {"text": "..."}`, then
  `event: done` / `data: {"reply": "...", "provider": "..."}` or
  `event: error` / `data: {"error": "...", "partial": "..."}`.
- Client disconnect stops the generator (`cancel_event`).
- Errors are sanitized as in the non-streaming route.

## Frontend

- Send with `fetch`, read `response.body.getReader()`, parse SSE frames.
- Create the ASH bubble immediately; append deltas as plain text and re-render
  markdown at most every ~80 ms (and once on done) to keep mobile cheap.
- Stop aborts the request and keeps the partial text with a "stopped" note.
- Error keeps the partial text and offers Retry.
- If the server answers with plain JSON (older server or no streaming
  provider), render it normally and do not show streaming-specific states.

## Tests

- Fake provider that yields chunks; assert order and final text.
- Failure before first delta → next provider is used.
- Failure after first delta → `StreamInterrupted` with the partial text, no
  second provider call.
- Quota recorded once per attempt.
- Abort/cancel stops the generator.
- Server SSE framing with a stubbed assistant stream (token required, no
  caching, correct event names).
- Frontend smoke: parser handles split frames and the non-stream fallback.

## Rollout

- Environment flag `ASH_STREAMING=1`, default off until the matrix is tested.
- Per-provider capability flag in `providers/registry.py`.
- Keep the non-streaming path as the permanent fallback.

## Acceptance criteria

- No reply text is ever duplicated or silently replaced across providers.
- The UI never shows a streaming state for a whole-reply response.
- Existing 628-test suite stays green; new stream tests are hermetic.

Estimate: provider adapters + router + assistant + SSE route + frontend ≈ one
focused implementation session with SAGE review; live verification needs
provider keys.
