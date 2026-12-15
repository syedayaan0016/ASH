# ASH Hybrid Free AI Infrastructure

Status: implemented (offline-verified). No commits/pushes/publication were made
while building this.

## Goal

Use legitimate free provider tiers first, switch automatically when a provider
is unavailable, rate-limited or out of quota, and fall back to a local model so
ASH can keep working offline. Paid providers are never required. Unknown quota
values are never treated as unlimited.

## Components

| Component | File | Responsibility |
| --- | --- | --- |
| Provider registry | `providers/registry.py` | Declarative metadata: endpoint, models, auth env, capabilities, free-tier flag, known limits, privacy, availability. No network I/O or secret reads. |
| Adapters + router | `providers/llm.py` | Uniform `chat()` adapters, capability/availability filters, cooldown, failover, local fallback, cancellation, sanitized errors. |
| Quota manager | `providers/quota.py` | Persistent per-provider requests, tokens, daily usage, rate-limit responses, last success, cooldowns. Locked and atomic. |
| Capability surface | `providers/capabilities.py` | Honest list of chat/image providers shown by the UI. |
| Tests | `tests/test_hybrid_*`, `tests/test_provider_registry.py`, `tests/test_quota.py` | Mocked adapters, failures, fallback, quota, privacy, concurrency and redaction. |

## Routing decisions

Default preference (`LLM_PROVIDER_PRIORITY` overrides):

```
gemini, groq, cloudflare-workers-ai, openrouter, sambanova,
ollama, llama-cpp, openai, anthropic, perplexity, deepseek
```

The order is policy, not a blind sequence. Before every request the router:

1. **Availability** — cloud providers need their key (Cloudflare also needs an
   account id); local providers need a successful loopback probe.
2. **Cooldown** — a provider in cooldown from a 429 or transient outage is
   skipped. Cooldowns are stored by the quota manager and the legacy cooldown
   file.
3. **Quota** — a provider whose known daily request or token budget is spent is
   skipped. Unknown budgets are not treated as exhausted or unlimited.
4. **Capabilities** — callers can require capabilities such as
   `system_prompt`; unsupported providers are skipped.
5. **Privacy** — `ASH_LOCAL_ONLY=1` removes every non-local provider.
   `ASH_PREFER_LOCAL=1` ranks local providers first without making the mode
   local-only.
6. **Paid safety** — `ASH_FREE_ONLY=1` removes paid providers. When unset,
   paid providers are skipped automatically while at least one configured free
   provider is available; a legacy paid-only installation still works.
7. **Latency** — measured latency is the tie-break between otherwise equal
   providers and is exposed in provider status.

If a cloud provider fails, the next eligible provider is tried. If all cloud
providers fail and a local server is running, the local provider is used. If no
provider can answer, ASH raises a clear offline error; it never fabricates a
successful reply.

### HTTP 429

- `Retry-After` is parsed as seconds or an HTTP date.
- The provider is recorded as rate-limited and cooled down for that delay
  (default 300 s when the header is absent). An existing longer cooldown is
  never shortened.
- The request is not retried in the same call; the router moves to the next
  provider. This avoids retry storms.
- `401`/`403`/`404` are configuration faults: no cooldown, so a fixed key or
  model is retried on the next user request instead of being hidden behind a
  cooldown.

### Transient failures

Network errors, timeouts and `5xx` are retried at most three times inside the
adapter with bounded exponential backoff, then the provider is cooled down for
60 s and the router fails over. `Retry-After` is honoured when present.

## Quota accounting

`automation/state/provider_quota.json` (override with `ASH_QUOTA_FILE`) stores
per provider:

- requests and daily requests;
- input/output tokens and daily tokens where the provider reports usage;
- rate-limit responses and transient errors;
- last successful request and last error;
- cooldown timestamp.

Daily counters reset when the date changes; lifetime counters remain. Updates
use a read-modify-write cycle guarded by a process lock plus `flock` where
available, and are written atomically. A corrupt file resets safely instead of
crashing chat.

Known limits configured in the registry:

- Groq: 30 requests/min, 1,000 requests/day.
- OpenRouter free models: 20 requests/min, 50 requests/day.
- SambaNova: 20 requests/min (daily/token limits unknown).
- Gemini, Cloudflare Workers AI, local providers: request/token limits unknown.
- Cloudflare free allowance is published as 10,000 Neurons/day; ASH does not
  track Neurons, so it does not pretend to know the remaining budget.

Provider limits change. Verify them in the provider console; the registry is
deliberately conservative and reports unknown values as unknown.

## Privacy controls

- API keys are read from the backend environment only. They are never embedded
  in the PWA, status payloads or registry metadata.
- Error messages and logs pass through secret redaction (`key=`, `token=`,
  `Authorization`, `Bearer`, `sk-`, `gsk_`, `AIza` patterns).
- Local endpoints must be literal loopback addresses; credentials in the URL,
  query strings, fragments and remote hosts are rejected (SSRF protection).
- Cloudflare account ids are validated before being interpolated into a URL.
- `ASH_LOCAL_ONLY=1` guarantees no cloud provider is called, including
  fallback and explicit `--provider` selection (which is refused, not
  silently redirected). Memory and prompts stay on the device.
- Switching providers never relaxes local-only mode. A failing cloud provider
  cannot cause a local-only request to be sent to the cloud.
- Local-only mode also blocks image generation, because every image adapter
  is a cloud service. Free-only mode refuses the paid OpenAI image adapter.
- Free-only routing constrains provider selection, not model ids. A paid
  `OPENROUTER_MODEL` is an explicit user override and is not rewritten.
- No account creation, key rotation, shared keys or paid spending is performed
  by ASH.

## Offline behavior

Offline mode is real only when a local server is running:

- **Ollama**: install Ollama, run `ollama serve`, then
  `ollama pull llama3.2`. Set `OLLAMA_HOST` if it is not
  `http://localhost:11434`.
- **llama.cpp**: run `llama-server` with a small quantized GGUF model and an
  OpenAI-compatible endpoint, for example
  `llama-server -m model.gguf --port 8080`. Set
  `LLAMACPP_ENDPOINT=http://localhost:8080` and `LLAMACPP_MODEL` if needed.

ASH never downloads large models automatically and never starts a local
server. It probes local availability with a short timeout and caches the result
for 30 s. If nothing is available, the response explicitly says no local
fallback is available; it does not claim offline success.

## Limitations

- No provider was contacted during implementation; adapters and routing are
  covered by mocked tests. Real free-tier behavior must be validated with each
  account.
- Streaming responses are not implemented; `chat()` returns complete text.
- Cancellation is cooperative between providers (`cancel_event`); an in-flight
  HTTP request is bounded by its timeout, not interrupted mid-socket.
- `Retry-After` is clamped to 1–3600 seconds so a hostile or broken value
  cannot disable a provider forever or remove the 429 cooldown.
- Quota write/read failures are logged once per provider and reported in
  provider status (`quota_store_error`, plus a sticky `quota_store_last_error`);
  a corrupt store resets to zero usage (visibly, not silently).
- Quota limits are estimates from public free tiers, not live provider headers.
- Token usage is recorded only when the provider returns it.
- Cloudflare Neuron usage is not tracked.
- Local model quality and speed depend entirely on the device and model size.
