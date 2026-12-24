# TITAN MISSION: ASH HIGH-USAGE AI POOL — Phase 1: Providers

## 1.1 free-tier provider verification

| Provider | free_tier | Available | API Key Required | Notes |
|---|---|---|---|---|
| **groq** | True | ✓ Yes (tested) | No | Working without configuration |
| **gemini** | True | ✗ No | Yes | Needs `GEMINI_API_KEY` |
| **cloudflare-workers-ai** | True | ✗ No | Yes | Needs `CLOUDFLARE_ACCOUNT_ID` + `CLOUDFLARE_API_KEY` |
| **openrouter** | True | ✗ No | Yes | Needs `OPENROUTER_API_KEY` |
| **sambanova** | True | ✗ No | Yes | Needs `SAMBANAVA_API_KEY` |
| **ollama** | True | ✗ No | Yes | Needs local ollama server |
| **llama-cpp** | True | ✗ No | Yes | Needs local llama.cpp server |

## 1.2 verified provider: groq

- **Only free-tier provider available without configuration**
- Model access: `mixtral-8x7b-32768`, `gemma-7b-it`, etc.
- Capabilities: chat, streaming
- Rate limits: 30 rpm, 1000 day (estimated)
- Usage: Tested successfully via `providers.llm.chat()`

## 1.3 provider eligibility rules (enforced by `providers.llm` router)

- `ASH_FREE_ONLY=1`: auto-enables when at least one free provider is configured; disables paid providers
- `ASH_ZERO_PAID_MODE=1`: always disables paid providers
- `ASH_LOCAL_ONLY=1`: removes every non-local provider (ollama, llama-cpp)
- `ASH_PREFER_LOCAL=1`: ranks local providers first without making mode local-only
- Cooldown: 429 `Retry-After` parsed as seconds or HTTP date; default 300s
- Unknown quota limits: not treated as exhausted or unlimited

## 1.3 implementation: provider registry integration

The existing `providers.registry.py` and `providers/llm.py` already provide the foundation. No new quota source needed — delegate to existing router/quota.

**Changes made**: None (existing infrastructure sufficient). 

**Verification**: 
- `groq` provider verified working without API key configuration
- `available_providers()` returns `['groq']` when no requirements specified
- Router eligibility checks functional

## 1.4 remaining free providers (require configuration)

| Provider | Required env vars | Status |
|---|---|---|
| gemini | `GEMINI_API_KEY` | Needs configuration |
| cloudflare-workers-ai | `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_KEY` | Needs configuration |
| openrouter | `OPENROUTER_API_KEY` | Needs configuration |
| sambanova | `SAMBANAVA_API_KEY` | Needs configuration |
| ollama | local server running | Needs setup |
| llama-cpp | local server running | Needs setup |

**Implementation note**: These can be integrated in future phases when API keys or local servers are available. For now, `groq` is the only usable free provider.

## 1.5 never enable paid fallback or automatic billing

- `ASH_FREE_ONLY` and `ASH_ZERO_PAID_MODE` env flags are already implemented in `providers.llm.py`
- Paid providers (`openai`, `anthropic`, `perplexity`) have `free_tier=False` in registry
- Router `_paid_allowed()` respects these flags
- No new paid-enablement code needed

