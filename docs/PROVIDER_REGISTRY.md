# ASH Hybrid Free AI — providers, setup and quota

ASH ships a hybrid AI engine built on the existing provider layer
(`providers/llm.py`) plus:

- `providers/registry.py` — declarative provider metadata.
- `providers/quota.py` — persistent per-provider usage and cooldowns.
- `providers/capabilities.py` — honest chat/image capability surface.

See [`docs/HYBRID_AI_PLAN.md`](HYBRID_AI_PLAN.md) for routing and design.

## Supported providers

| Provider | ID | Cost tier | Credential | Default model |
| --- | --- | --- | --- | --- |
| Google Gemini | `gemini` | Free tier with quota | `GEMINI_API_KEY` | `gemini-2.0-flash` |
| Groq | `groq` | Free tier | `GROQ_API_KEY` | `llama-3.3-70b-versatile` |
| Cloudflare Workers AI | `cloudflare-workers-ai` | Free daily Neurons | `CLOUDFLARE_WORKERS_AI_API_KEY` + `CLOUDFLARE_ACCOUNT_ID` | `@cf/meta/llama-3.1-8b-instruct` |
| OpenRouter | `openrouter` | Free models | `OPENROUTER_API_KEY` | `meta-llama/llama-3.3-70b-instruct:free` |
| SambaNova Cloud | `sambanova` | Free tier | `SAMBA_NOVA_API_KEY` | `Meta-Llama-3.3-70B-Instruct` |
| Ollama | `ollama` | Local | none (`OLLAMA_HOST`) | `llama3.2` |
| llama.cpp | `llama-cpp` | Local | none (`LLAMACPP_ENDPOINT`) | `local-model` |
| OpenAI | `openai` | Paid | `OPENAI_API_KEY` | `gpt-4o-mini` |
| Anthropic | `anthropic` | Paid | `ANTHROPIC_API_KEY` | `claude-3-5-haiku-20241022` |
| Perplexity | `perplexity` | Paid | `PERPLEXITY_API_KEY` | `sonar` |
| DeepSeek | `deepseek` | Varies | `DEEPSEEK_API_KEY` | `deepseek-chat` |

Paid providers are present for compatibility. `ASH_FREE_ONLY=1` removes them.
When unset, they are skipped automatically while a configured free provider is
usable, so a paid-only legacy install still works.

## Setup

1. Copy `.env.example` to `.env` and fill only the providers you use.
2. Never commit `.env`. This repository only ships placeholders.
3. Restart ASH after changing keys or endpoints.
4. Check the router without spending a request:

```sh
python dev.py providers
```

The status payload lists availability, cooldown, privacy, health, latency and
per-provider usage. It never includes keys.

### Gemini

```dotenv
GEMINI_API_KEY=your-key
# GEMINI_MODEL=gemini-2.0-flash
```

Create a key in Google AI Studio. Free-tier quotas vary by model and region.
ASH does not assume a daily request limit for Gemini; its quota is unknown
until the provider returns `429`.

### Groq

```dotenv
GROQ_API_KEY=your-key
# GROQ_MODEL=llama-3.3-70b-versatile
```

The registry uses a conservative estimate of 30 requests/minute and 1,000
requests/day. Verify current limits in the Groq console.

### Cloudflare Workers AI

```dotenv
CLOUDFLARE_WORKERS_AI_API_KEY=your-token
CLOUDFLARE_ACCOUNT_ID=your-account-id
# CLOUDFLARE_WORKERS_AI_MODEL=@cf/meta/llama-3.1-8b-instruct
```

`CLOUDFLARE_API_TOKEN` is accepted as a fallback token if the dedicated
variable is empty. Both the token and a valid account id are required. The
account id is validated before use in a URL. The free allowance is published
as 10,000 Neurons/day; ASH does not track Neuron consumption.

### OpenRouter

```dotenv
OPENROUTER_API_KEY=your-key
# OPENROUTER_MODEL=meta-llama/llama-3.3-70b-instruct:free
```

Use a model whose id ends in `:free`. Free models have their own rate limits;
the registry uses 20 requests/minute and 50 requests/day as a conservative
estimate.

### SambaNova

```dotenv
SAMBA_NOVA_API_KEY=your-key
# SAMBA_NOVA_MODEL=Meta-Llama-3.3-70B-Instruct
```

SambaNova Cloud offers a free tier without a payment method. The registry
tracks a 20 requests/minute estimate; daily and token limits are treated as
unknown.

### Ollama (local)

```sh
ollama serve
ollama pull llama3.2
```

```dotenv
OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=llama3.2
```

Small quantized models are recommended on phones. ASH never downloads models
and never starts the server. Availability is probed at `/api/tags` with a short
timeout and cached for 30 seconds.

### llama.cpp (local, OpenAI-compatible)

```sh
llama-server -m model.gguf --port 8080
```

```dotenv
LLAMACPP_ENDPOINT=http://localhost:8080
LLAMACPP_MODEL=local-model
```

ASH probes `/v1/models`. The endpoint must be loopback; remote hosts,
credentials in the URL, query strings and fragments are rejected. No auth
header is sent to llama.cpp.

## Routing

Default preference:

```
gemini, groq, cloudflare-workers-ai, openrouter, sambanova,
ollama, llama-cpp, openai, anthropic, perplexity, deepseek
```

Override with `LLM_PROVIDER_PRIORITY` (comma-separated ids). The router then
filters by availability, cooldown, known quota exhaustion, required
capabilities and privacy. Latency is the tie-break. See
[`docs/HYBRID_AI_PLAN.md`](HYBRID_AI_PLAN.md).

## Quota manager

```dotenv
ASH_QUOTA_FILE=automation/state/provider_quota.json
```

Tracks requests, daily requests, tokens where reported, rate-limit responses,
transient errors, last success and cooldown. Counters reset daily; lifetime
totals remain. Unknown limits remain `None` and are never treated as unlimited.
Writes are locked and atomic; a corrupt file resets safely. A write or read
failure is logged (once per provider until recovery) and reported as
`quota_store_error` in provider status (`"io"` or `"corrupt"`) instead of
silently reporting zero usage. `quota_store_last_error` keeps the most recent
event with its timestamp, so a repaired or reset store stays auditable.

Inspect usage from Python:

```python
from providers.quota import get_quota_manager
print(get_quota_manager().snapshot())
```

## Privacy modes

```dotenv
# No request leaves the device; explicit --provider is refused too.
ASH_LOCAL_ONLY=1

# Prefer local providers but still allow cloud fallback.
ASH_PREFER_LOCAL=1

# Never select a paid provider (a paid OPENROUTER_MODEL is an explicit
# user override and is not rewritten).
ASH_FREE_ONLY=1
```

Local-only mode is the only setting that guarantees prompts and memory stay on
the device. A provider failing over can never override it, and an explicit
`--provider` request is refused instead of bypassing it. Image generation is
blocked in local-only mode because every image adapter is cloud-hosted.

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| `No providers are available` | No cloud key is configured and no local server answered. Add a key or start Ollama/llama.cpp. |
| `All providers failed ... offline` | Every eligible cloud provider failed and no local fallback is running. Inspect `python dev.py providers`. |
| Provider stuck in cooldown | It returned `429` or a transient failure. Wait for the cooldown or fix the key; `401/403/404` do not cause a cooldown. |
| Cloudflare unavailable | Both the token and account id are required; the account id must match `[A-Za-z0-9_-]{1,64}`. |
| Ollama not detected | Confirm `OLLAMA_HOST` is loopback and `ollama serve` answers `/api/tags`. |
| llama.cpp not detected | Confirm the server answers `http://localhost:8080/v1/models` and the endpoint is loopback. |
| Paid provider is skipped | A free provider is available. Set `ASH_FREE_ONLY=0` only if you intend to spend money. |
| Quota seems wrong | Limits are conservative public estimates. Check the provider console; unknown limits are not enforced. A `quota_store_error` in provider status means the store could not be read or written and usage may be under-reported. |

## Verified vs unverified

- **Verified locally:** mocked adapter URLs/headers, missing/invalid credentials,
  `401/403` no cooldown, `429` `Retry-After`, `500` retries, timeouts, failover,
  local fallback, local-only privacy, quota exhaustion, quota persistence,
  daily reset, thread concurrency, cancellation and secret redaction; full test
  suite. Cross-process quota locking is verified manually, not yet in the suite.
- **Not verified against live services:** real provider responses, current
  free-tier limits, account-specific quotas and real local model quality.
  No provider was contacted during implementation.
